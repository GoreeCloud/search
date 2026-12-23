"""Going on from an earlier crawl, reading sitemaps and asking for changes only."""
import contextlib
import gzip
import io
import json
import sqlite3
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from adapters.extraction import ENGINE
from cli.main import main as search_main
from crawling.content import ContentRejected
from crawling.freshness import Known, version_marks
from crawling.job import CrawlLimits, CrawlScope, Progress, TransportError
from crawling.resume import continuation
from crawling.sitemap import MAX_SITEMAP_BYTES, read_sitemap
from crawling.urls import parse_url
from library.records import load_report, to_harvest
from library.store import Library
from test_crawl_command import START, CommandCase
from test_crawl_job import SITE, World, article, reasons, redirect
from workers.client import IsolatedReader

BASE = parse_url(f"{SITE}/sitemap.xml")
DATE = "Tue, 22 Dec 2026 10:00:00 GMT"
HTML = {"content-type": "text/html"}


def urlset(*addresses, tag="urlset", item="url"):
    entries = "".join(f"<{item}><loc>{address}</loc><lastmod>2026-12-01</lastmod></{item}>"
                      for address in addresses)
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<{tag} xmlns="http://www.sitemaps.org/'
            f'schemas/sitemap/0.9">{entries}</{tag}>').encode()


def index(*addresses):
    return urlset(*addresses, tag="sitemapindex", item="sitemap")


def robots(*sitemaps, rules="User-agent: *\nDisallow: /private\n"):
    return (200, {}, (rules + "".join(f"Sitemap: {url}\n" for url in sitemaps)).encode())


class SitemapReadingTests(unittest.TestCase):
    def read(self, body, limit=100):
        return read_sitemap(body, BASE, limit)

    def paths(self, body, limit=100):
        return [url.url.removeprefix(SITE) for url in self.read(body, limit).pages]

    def test_formats(self):
        pages = urlset(f"{SITE}/a", f"\n {SITE}/b?x=1&amp;y=2 ", f"{SITE}/a")
        for name, body in {
            "xml": pages, "gzip": gzip.compress(pages), "mark": b"\xef\xbb\xbf" + pages,
            "blank line": b"\n" + pages,
            "text": f"{SITE}/a\r\n\r\n{SITE}/b?x=1&y=2\n{SITE}/a".encode(),
            "no namespace": pages.replace(b' xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"',
                                          b""),
            "bad markup": pages.replace(b"&amp;", b"&").replace(b"</urlset>", b""),
            "image entries": pages.replace(
                b"</url>", b'<i:image xmlns:i="urn:i"><i:loc>https://example.com/i.png'
                           b"</i:loc></i:image></url>"),
        }.items():
            with self.subTest(name=name):
                self.assertEqual(self.paths(body), ["/a", "/b?x=1&y=2"])

    def test_an_index_names_sitemaps_and_no_pages(self):
        found = self.read(index(f"{SITE}/1.xml", f"{SITE}/2.xml.gz"))
        self.assertEqual((found.pages, len(found.nested)), ((), 2))

    def test_bad_addresses_are_counted(self):
        found = self.read(urlset("https://10.0.0.1/", "file:///etc/passwd", "", f"{SITE}/ok"))
        self.assertIn(f"{SITE}/ok", [url.url for url in found.pages])
        self.assertEqual((found.rejected["ip_literal_host"],
                          found.rejected["unsupported_scheme"]), (1, 1))
        found = self.read(urlset(*(f"{SITE}/{i}" for i in range(9))), 4)
        self.assertEqual((len(found.pages), found.rejected), (4, {"sitemap_url_limit": 1}))

    def test_other_content_is_refused(self):
        for reason, body in (
            ("not_a_sitemap", b"<!doctype html><html><body>Not found</body></html>"),
            ("not_a_sitemap", b"<rss><channel/></rss>"), ("not_a_sitemap", b"<"),
            ("not_a_sitemap", b"\xff\xfe\x00"), ("invalid_encoding", b"\x1f\x8bnot gzip"),
            ("body_too_large", gzip.compress(b" " * (MAX_SITEMAP_BYTES + 1))),
        ):
            with self.subTest(body=body[:20]), self.assertRaises(ContentRejected) as caught:
                self.read(body)
            self.assertEqual(caught.exception.reason, reason)

    def test_entities_are_neither_expanded_nor_fetched(self):
        document = (b'<!DOCTYPE urlset [<!ENTITY f SYSTEM "file:///etc/hostname">'
                    b'<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;">]>'
                    b"<urlset><url><loc>https://example.com/&f;</loc></url>"
                    b"<url><loc>https://example.com/&b;</loc></url></urlset>")
        self.assertEqual(self.paths(document), ["/"])

    def test_the_sandbox_gives_the_same_answer(self):
        reader = IsolatedReader()
        for body in (urlset(f"{SITE}/a", "https://10.0.0.1/"), index(f"{SITE}/1.xml"),
                     gzip.compress(urlset(f"{SITE}/a")), f"{SITE}/a\n{SITE}/\u00e9".encode()):
            self.assertEqual(reader.sitemap(body, BASE, 50), self.read(body, 50))
        self.assertEqual(reader.sitemap(urlset(*(f"{SITE}/{i}" for i in range(9))), BASE, 4),
                         self.read(urlset(*(f"{SITE}/{i}" for i in range(9))), 4))
        with self.assertRaises(ContentRejected) as caught:
            reader.sitemap(b"<html/>", BASE, 5)
        self.assertEqual(caught.exception.reason, "not_a_sitemap")

    def test_a_large_sitemap_fits_the_sandbox(self):
        body = urlset(*(f"{SITE}/articles/2026/12/a-long-enough-address-{i}"
                        for i in range(20_000)))
        self.assertLess(len(body), MAX_SITEMAP_BYTES)
        self.assertEqual(len(IsolatedReader().sitemap(body, BASE, 20_000).pages), 20_000)

    def test_a_taken_over_reader_is_contained_and_checked(self):
        answer = {"pages": [], "nested": [], "rejected": {}}
        for changes in ({"pages": ["https://10.0.0.1/"]}, {"pages": ["https://EXAMPLE.com/"]},
                        {"nested": ["file:///x"]}, {"pages": [f"{SITE}/"] * 6}, {"pages": "x"},
                        {"rejected": {"<b>": 1}}, {"rejected": {"a": "1"}},
                        {"rejected": {"a": 10**9}}, {"rejected": []}, {"pages": None}):
            reader = IsolatedReader(module="hostile_worker")
            with self.subTest(changes=changes), self.assertRaises(ContentRejected) as caught:
                reader.sitemap(json.dumps({**answer, **changes}).encode(), BASE, 5)
            self.assertEqual(caught.exception.reason, "reader_invalid")
        with self.assertRaises(ContentRejected) as caught:
            IsolatedReader(module="hostile_worker").sitemap(b"quit", BASE, 5)
        self.assertEqual(caught.exception.reason, "reader_crashed")


class SitemapCrawlTests(unittest.TestCase):
    def crawl(self, answer=None, pages=None, **options):
        world = World({f"{SITE}/": article("home", "/a"), f"{SITE}/a": article("river"),
                       f"{SITE}/robots.txt": robots(f"{SITE}/s.xml"),
                       f"{SITE}/s.xml": answer or (200, {}, urlset(f"{SITE}/a", f"{SITE}/b")),
                       f"{SITE}/b": article("forest"), **(pages or {})})
        return world, world.crawl(**options)

    def test_pages_without_a_link_are_found(self):
        world, report = self.crawl()
        self.assertEqual(world.paths, ["/robots.txt", "/", "/a", "/s.xml", "/b"])
        self.assertEqual(report.sitemaps, {f"{SITE}/s.xml": "sitemap_read"})
        self.assertEqual((report.stopped, report.pages[-1].depth), ("complete", 1))
        self.assertNotIn("/s.xml", reasons(report))

    def test_an_index_is_followed_once(self):
        world, report = self.crawl((200, {}, index(f"{SITE}/s.xml", f"{SITE}/t.xml")),
                                   {f"{SITE}/t.xml": (200, {}, index(f"{SITE}/s.xml"))})
        self.assertEqual(world.paths.count("/s.xml"), 1)
        self.assertEqual(set(report.sitemaps), {f"{SITE}/s.xml", f"{SITE}/t.xml"})

    def test_scope_and_rules_apply(self):
        named = [f"{SITE}/private/s.xml", "https://other.com/s.xml", "https://10.0.0.1/s.xml",
                 "/relative.xml", "http://example.com/s.xml", f"{SITE}/s.xml"]
        entries = [f"{SITE}/private/x", "https://other.com/", "http://example.com/b"]
        world, report = self.crawl((200, {}, urlset(*entries)),
                                   {f"{SITE}/robots.txt": robots(*named)})
        self.assertEqual(world.paths, ["/robots.txt", "/", "/a", "/s.xml"])
        self.assertEqual({url for _, url, *_ in world.requests if SITE not in url}, set())
        self.assertEqual(report.sitemaps[named[0]], "robots_disallowed")
        self.assertEqual(reasons(report)["/private/x"], "robots_disallowed")
        self.assertEqual(report.links_rejected, {
            "sitemap_host_out_of_scope": 1, "sitemap_ip_literal_host": 1,
            "sitemap_unsupported_scheme": 1, "sitemap_insecure_scheme": 1,
            "host_out_of_scope": 1, "insecure_scheme": 1})

    def test_only_pages_under_the_path_prefix_are_added(self):
        world = World({f"{SITE}/docs/": article("docs"), f"{SITE}/docs/x": article("x"),
                       f"{SITE}/robots.txt": robots(f"{SITE}/s.xml"),
                       f"{SITE}/s.xml": (200, {}, urlset(f"{SITE}/docs/x", f"{SITE}/b"))})
        world.crawl(f"{SITE}/docs/", scope=CrawlScope(frozenset({"example.com"}),
                                                      path_prefix="/docs/"))
        self.assertEqual(world.paths, ["/robots.txt", "/docs/", "/s.xml", "/docs/x"])

    def test_redirects_are_admitted_again(self):
        for target, reason in (("https://other.com/s.xml", "redirect_host_out_of_scope"),
                               ("/private/s.xml", "robots_disallowed")):
            _, report = self.crawl(redirect(target))
            self.assertEqual(report.sitemaps, {f"{SITE}/s.xml": reason})

    def test_failures_do_not_end_the_job(self):
        for reason, answer in {"http_error": (404, {}, b""), "timeout": TransportError("timeout"),
                               "not_a_sitemap": article("missing"),
                               "unsupported_encoding": (200, {"content-encoding": "br"}, b"x"),
                               }.items():
            _, report = self.crawl(answer)
            self.assertEqual((report.stopped, list(report.sitemaps.values())),
                             ("complete", [reason]))

    def test_limits(self):
        for options in ({"max_sitemaps": 0}, {"max_depth": 0}):
            world, report = self.crawl(limits=CrawlLimits(**options))
            self.assertNotIn("/s.xml", world.paths)
            self.assertEqual((report.stopped, report.pending_sitemaps), ("complete", ()))
        _, report = self.crawl((200, {}, index(*(f"{SITE}/{i}.xml" for i in range(5)))),
                               limits=CrawlLimits(max_sitemaps=3))
        self.assertEqual((report.stopped, len(report.sitemaps), len(report.pending_sitemaps)),
                         ("sitemap_budget", 3, 3))
        world, report = self.crawl(limits=CrawlLimits(max_pages=2))
        self.assertNotIn("/s.xml", world.paths)
        self.assertEqual(report.pending_sitemaps, (f"{SITE}/s.xml",))
        _, report = self.crawl((200, {}, index(*(f"{SITE}/{i}.xml" for i in range(9)))),
                               limits=CrawlLimits(max_frontier=4))
        self.assertEqual(report.links_rejected["sitemap_frontier_full"], 6)

    def test_a_sitemap_cannot_exceed_the_byte_budget(self):
        _, report = self.crawl((200, {}, b" " * 700_000),
                               limits=CrawlLimits(max_total_bytes=600_000))
        self.assertEqual(report.sitemaps, {f"{SITE}/s.xml": "body_too_large"})


class VersionMarkTests(unittest.TestCase):
    def test_only_standard_forms_are_used(self):
        for etag in ('"a"', 'W/"a-1"'):
            self.assertEqual(version_marks({"etag": etag}), (etag, ""))
        for etag in ("a", '""', '"a\r\nX: y"', '"a" ', '"\u00e9"', f'"{"a" * 201}"', '"a""b"'):
            self.assertEqual(version_marks({"etag": etag}), ("", ""))
        self.assertEqual(version_marks({"last-modified": DATE}), ("", DATE))
        for modified in ("2026-12-22", DATE + "\r\nX: y", DATE.replace("GMT", "CST"),
                         DATE.replace("22", "\u0662\u0662")):
            self.assertEqual(version_marks({"last-modified": modified}), ("", ""))

    def test_conditions(self):
        self.assertEqual(Known("x", '"a"', DATE).conditions(), {"if-none-match": '"a"'})
        self.assertEqual(Known("x", "", DATE).conditions(), {"if-modified-since": DATE})
        self.assertEqual(Known("x", '"a"\r\nX: y', "soon").conditions(), {})


class ChangedPagesTests(unittest.TestCase):
    """A site that answers 304 whenever the page is asked for with its version."""

    def setUp(self):
        self.site = {f"{SITE}/": ('"1"', article("home", "/a", "/b", "/a")),
                     f"{SITE}/a": ('"1"', article("river", "/c")),
                     f"{SITE}/b": ("", article("forest")), f"{SITE}/c": ('"1"', article("lake"))}
        self.extra = {}

    def world(self):
        world = World({})
        fetch = world.get

        def get(destination, url, headers, *limits):
            if url.url in self.site:
                etag, body = self.site[url.url]
                same = etag and headers.get("if-none-match") == etag
                world.pages[url.url] = ((304, self.extra, b"") if same else
                                        (200, {**HTML, "etag": etag, **self.extra}, body))
            return fetch(destination, url, headers, *limits)
        world.get = get
        return world

    def crawl(self, known=None, **options):
        world = self.world()
        report = world.crawl(known=(known or {}).get, **options)
        kept = {page.url: Known(page.sha256, page.etag, page.modified, page.links)
                for page in report.pages}
        return world, report, kept

    def test_unchanged_pages_are_confirmed_and_their_links_followed(self):
        _, first, known = self.crawl()
        self.assertEqual(len(first.pages), 4)
        self.assertEqual(first.pages[0].links, (f"{SITE}/a", f"{SITE}/b"))
        self.site[f"{SITE}/c"] = ('"2"', article("ocean"))
        world, second, _ = self.crawl(known)
        self.assertEqual(world.paths, ["/robots.txt", "/", "/a", "/b", "/c"])
        self.assertEqual(reasons(second), {"/": "unchanged", "/a": "unchanged",
                                           "/b": "extracted", "/c": "extracted"})
        self.assertEqual([page.sha256 for page in second.unchanged],
                         [known[f"{SITE}/"].sha256, known[f"{SITE}/a"].sha256])
        self.assertLess(second.received_bytes, first.received_bytes)

    def test_nothing_but_the_version_is_added_to_a_request(self):
        _, _, known = self.crawl()
        world, *_ = self.crawl(known)
        sent = {url.removeprefix(SITE): headers for _, url, _, headers, _ in world.requests}
        self.assertEqual(sent["/"]["if-none-match"], '"1"')
        for path in ("/robots.txt", "/b"):
            self.assertEqual(set(sent[path]), {"user-agent", "accept", "accept-encoding"})

    def test_a_header_can_still_withdraw_permission(self):
        _, _, known = self.crawl()
        self.extra = {"x-robots-tag": "noindex"}
        _, report, _ = self.crawl(known)
        self.assertEqual((reasons(report)["/"], report.unchanged), ("noindex", []))
        self.extra = {"x-robots-tag": "nofollow"}
        world, report, _ = self.crawl(known)
        self.assertEqual(world.paths, ["/robots.txt", "/"])
        self.assertEqual(reasons(report), {"/": "unchanged"})

    def test_an_unasked_304_is_an_error(self):
        for known in ({}, {f"{SITE}/": Known("0" * 64)}):
            world = World({f"{SITE}/": (304, {}, b"")})
            report = world.crawl(known=known.get)
            self.assertEqual((reasons(report), report.unchanged), ({"/": "http_error"}, []))

    def test_links_of_an_unchanged_page_are_admitted_again(self):
        _, _, known = self.crawl()
        page = known[f"{SITE}/"]
        links = ("https://other.com/", f"{SITE}/c", *(f"{SITE}/x{i}" for i in range(9)))
        known[f"{SITE}/"] = Known(page.sha256, page.etag, "", links)
        world, report, _ = self.crawl(known, limits=CrawlLimits(max_links_per_page=2))
        self.assertEqual(world.paths, ["/robots.txt", "/", "/c"])
        self.assertEqual(report.links_rejected["host_out_of_scope"], 1)
        world, *_ = self.crawl(known, limits=CrawlLimits(max_depth=0))
        self.assertEqual(world.paths, ["/robots.txt", "/"])

    def test_the_final_address_of_a_redirect_is_asked_for(self):
        _, _, known = self.crawl()
        world = self.world()
        world.pages[f"{SITE}/old"] = redirect("/c")
        report = world.crawl(f"{SITE}/old", known=known.get)
        self.assertEqual([page.url for page in report.unchanged], [f"{SITE}/c"])

    def test_an_unchanged_copy_of_another_page_is_a_duplicate(self):
        _, _, known = self.crawl()
        known[f"{SITE}/a"] = Known(known[f"{SITE}/"].sha256, '"1"')
        self.assertEqual(reasons(self.crawl(known)[1])["/a"], "duplicate_content")


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.pages = {f"{SITE}/": article("home", *(f"/{i}" for i in range(6))),
                      f"{SITE}/robots.txt": robots(f"{SITE}/s.xml"),
                      f"{SITE}/s.xml": (200, {}, urlset(f"{SITE}/hidden")),
                      f"{SITE}/hidden": article("hidden")}
        self.pages |= {f"{SITE}/{i}": article(f"topic{i}") for i in range(6)}
        self.limits = CrawlLimits(max_pages=3)

    def saved(self, report, earlier=None):
        """Return the report as the command saves it."""
        earlier = earlier or Progress()
        return json.loads(json.dumps({
            "start": [START], "limits": asdict(self.limits),
            "scope": {"hosts": ["example.com"], "include_subdomains": False,
                      "path_prefix": "/", "allow_http": False, "ports": [80, 443]},
            **asdict(report), "earlier": {name: sorted(getattr(earlier, name))
                                          for name in ("visited", "content", "sitemaps")}}))

    def go_on(self, report, earlier=None, **options):
        world = World(self.pages)
        left = continuation(self.saved(report, earlier))
        options.setdefault("limits", self.limits)
        return world, world.crawler(**options).run(left.start, left.progress), left.progress

    def test_several_parts_equal_one_crawl(self):
        whole = World(self.pages).crawl()
        report, earlier, pages, paths = World(self.pages).crawl(limits=self.limits), None, [], []
        for _ in range(9):
            pages += report.pages
            if report.stopped == "complete":
                break
            world, report, earlier = self.go_on(report, earlier)
            paths += world.paths
        self.assertEqual(pages, whole.pages)
        self.assertEqual(sorted(set(paths) - {"/robots.txt"}),
                         ["/2", "/3", "/4", "/5", "/hidden", "/s.xml"])
        self.assertEqual(len([path for path in paths if path != "/robots.txt"]), 6)

    def test_a_sitemap_is_read_once_however_many_parts_there_are(self):
        self.pages = {START: article("home"), f"{SITE}/robots.txt": robots(f"{SITE}/s.xml"),
                      f"{SITE}/s.xml": (200, {}, urlset(*(f"{SITE}/{i}" for i in range(6)))),
                      **{f"{SITE}/{i}": article(f"topic{i}") for i in range(6)}}
        self.limits = CrawlLimits(max_pages=2)
        world, earlier = World(self.pages), None
        report, paths = world.crawl(limits=self.limits), list(world.paths)
        for _ in range(3):
            world, report, earlier = self.go_on(report, earlier)
            paths += world.paths
        self.assertEqual((report.stopped, paths.count("/s.xml")), ("complete", 1))

    def test_temporary_failures_are_tried_again(self):
        self.pages |= {f"{SITE}/1": TransportError("timeout"), f"{SITE}/2": (500, {}, b""),
                       f"{SITE}/3": (404, {}, b""), f"{SITE}/s.xml": TransportError("timeout")}
        report = World(self.pages).crawl()
        self.assertEqual(report.stopped, "complete")
        self.pages |= {f"{SITE}/1": article("one"), f"{SITE}/2": article("two"),
                       f"{SITE}/s.xml": (200, {}, urlset(f"{SITE}/hidden"))}
        world, report, _ = self.go_on(report)
        self.assertEqual(world.paths, ["/robots.txt", "/1", "/2", "/s.xml", "/hidden"])

    def test_content_seen_before_stays_a_duplicate(self):
        self.pages[f"{SITE}/4"] = self.pages[f"{SITE}/0"]
        report = World(self.pages).crawl(limits=self.limits)
        _, report, _ = self.go_on(report, limits=CrawlLimits())
        self.assertEqual(reasons(report)["/4"], "duplicate_content")

    def test_what_is_left_is_admitted_again(self):
        report = World(self.pages).crawl(limits=self.limits)
        self.pages[f"{SITE}/robots.txt"] = (200, {}, b"User-agent: *\nDisallow: /4")
        world, found, _ = self.go_on(report, limits=CrawlLimits())
        self.assertEqual(reasons(found)["/4"], "robots_disallowed")
        report.pending = (("https://other.com/", 1), (f"{SITE}/5", 9))
        report.pending_sitemaps = ("https://other.com/s.xml",)
        world, found, _ = self.go_on(report)
        self.assertEqual(world.requests, [])
        self.assertEqual(found.links_rejected, {"host_out_of_scope": 1, "depth_limit": 1,
                                                "sitemap_host_out_of_scope": 1})

    def test_damaged_reports_are_refused(self):
        good = self.saved(World(self.pages).crawl(limits=self.limits))
        continuation(good)
        for change in ({"scope": {}}, {"scope": None}, {"outcomes": [{}]}, {"pending": [["x", 1]]},
                       {"pending": [["https://10.0.0.1/", 1]]}, {"pending": [[f"{SITE}/a"]]},
                       {"pending": [["https://EXAMPLE.com/", 1]]}, {"pages": 1},
                       {"start": ["file:///x"]}, {"limits": {}}, {"earlier": []},
                       {"pending_sitemaps": ["x"]},
                       {"scope": {**good["scope"], "allow_http": "no"}},
                       {"scope": {**good["scope"], "hosts": ["10.0.0.1"]}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                continuation({**good, **change})


class CollectionTests(CommandCase):
    def collection(self, name="family"):
        opened = Library(self.folder / ".local/share/goreecloud/search").open(name)
        self.addCleanup(opened.close)
        return opened

    def answer(self, etag, *page, **extra):
        return (200, {**HTML, "etag": etag, **extra}, article(*page))

    def recrawl(self, *arguments):
        self.world = World({**self.world.pages})
        return self.run_command(START, "--into", "family", *arguments)

    def test_a_second_crawl_asks_for_changes_only(self):
        self.world.pages |= {START: self.answer('"1"', "home", "/a"),
                             f"{SITE}/a": self.answer('"1"', "river")}
        self.assertIn("2 added", self.run_command(START, "--into", "family")[1])
        with self.collection() as kept:
            self.assertEqual(kept.known(START, ENGINE).links, (f"{SITE}/a",))
            self.assertIsNone(kept.known(START, "another/1"))
            self.assertIsNone(kept.known(f"{SITE}/none", ENGINE))
        self.world.pages |= {START: (304, {}, b""), f"{SITE}/a": self.answer('"2"', "lake")}
        status, shown = self.recrawl()
        self.assertEqual(status, 0)
        self.assertIn("0 added, 1 updated, 1 unchanged", shown)
        self.assertIn("Pages: 1. Unchanged: 1.", shown)
        with self.collection() as kept:
            self.assertEqual(kept.known(f"{SITE}/a", ENGINE).etag, '"2"')
            self.assertEqual(kept.search("river").total, 0)
            kept.verify()
        self.world.pages |= {START: (304, {}, b""), f"{SITE}/a": (304, {}, b"")}
        self.assertEqual(self.recrawl()[0], 0)

    def test_refetch_asks_for_everything(self):
        self.world.pages[START] = self.answer('"1"', "home")
        self.recrawl()
        self.recrawl("--refetch")
        self.assertNotIn("if-none-match", self.world.requests[1][3])

    def test_a_deleted_page_is_forgotten_completely(self):
        self.world.pages |= {START: self.answer('"secret-mark"', "home", "/secret-link")}
        self.recrawl()
        with self.collection() as kept:
            self.assertTrue(kept.delete(1))
            self.assertIsNone(kept.known(START, ENGINE))
        raw = next((self.folder / ".local/share/goreecloud/search").iterdir()).read_bytes()
        self.assertNotIn(b"secret", raw)

    def test_a_page_without_marks_is_read_again(self):
        self.world.pages[START] = self.answer('"1"', "home")
        self.recrawl()
        self.world.pages[START] = article("changed")
        self.recrawl()
        with self.collection() as kept:
            self.assertIsNone(kept.known(START, ENGINE))

    def test_an_older_version_can_go_on_using_the_collection(self):
        self.world.pages[START] = self.answer('"1"', "home")
        self.recrawl()
        path = self.folder / ".local/share/goreecloud/search/family.sqlite3"
        with contextlib.closing(sqlite3.connect(path)) as old:
            self.assertEqual(old.execute("PRAGMA user_version").fetchone(), (1,))
            old.execute("UPDATE documents SET sha256 = ?, text = 'new words'", ("0" * 64,))
            old.commit()
        with self.collection() as kept:
            self.assertIsNone(kept.known(START, ENGINE))
            kept.verify()

    def test_a_damaged_memory_never_stops_a_crawl(self):
        self.world.pages[START] = self.answer('"1"', "home", "/a")
        self.recrawl()
        path = self.folder / ".local/share/goreecloud/search/family.sqlite3"
        for change in ("UPDATE known SET links = 'file:///x'", "DROP TABLE known"):
            with contextlib.closing(sqlite3.connect(path)) as raw:
                raw.execute(change)
                raw.commit()
            with self.collection() as kept:
                self.assertIsNone(kept.known(START, ENGINE))
        self.assertEqual(self.recrawl()[0], 0)

    def test_a_confirmation_only_touches_the_same_content(self):
        self.world.pages[START] = self.answer('"1"', "home")
        self.recrawl("--output", self.output)
        report = json.loads(self.output.read_text())
        page = report["pages"][0]
        with self.collection() as kept:
            before = kept.get(1).fetched_at
            for sha256, at, count in (("0" * 64, "2099-01-01T00:00:00+00:00", 0),
                                      (page["sha256"], "2000-01-01T00:00:00+00:00", 0),
                                      (page["sha256"], "2099-01-01T00:00:00+00:00", 1)):
                changes = kept.add(to_harvest({**report, "pages": [], "outcomes": [], "unchanged": [
                    {"url": START, "sha256": sha256, "checked_at": at}]}))
                self.assertEqual(changes.unchanged, count)
            self.assertNotEqual(kept.get(1).fetched_at, before)

    def test_damaged_additions_are_refused(self):
        self.crawl()
        report = json.loads(self.output.read_text())
        page = {**report["pages"][0], "etag": '"1"'}
        for change in ({"pages": [{**page, "links": ["file:///x"]}]},
                       {"pages": [{**page, "links": 1}]}, {"pages": [{**page, "etag": 1}]},
                       {"unchanged": [{}]}, {"unchanged": [{"url": START, "sha256": 1,
                                                            "checked_at": page["fetched_at"]}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                to_harvest({**report, **change})


class ResumeCommandTests(CommandCase):
    def test_a_stopped_crawl_goes_on_from_its_report(self):
        status, shown = self.crawl("--max-pages", 1, "--into", "family")
        self.assertIn("Stopped: page_budget. Pages: 1.", shown)
        self.assertIn("Not visited: 2.", shown)
        self.world = World({**self.world.pages})
        second = self.folder / "second.json"
        status, shown = self.run_command("--resume", self.output, "--max-pages", 1,
                                         "--output", second, "--into", "family")
        self.assertEqual((status, self.world.paths), (0, ["/robots.txt", "/a"]))
        self.world = World({**self.world.pages})
        status, shown = self.run_command("--resume", second, "--into", "family")
        self.assertEqual((status, self.world.paths), (0, ["/robots.txt", "/b"]))
        self.assertIn("Stopped: complete.", shown)
        third = self.folder / "third.json"
        self.run_command(START, "--output", third)
        self.world.requests.clear()
        self.assertEqual(self.run_command("--resume", third, "--into", "family")[0], 0)
        self.assertEqual(self.world.requests, [])
        with contextlib.redirect_stdout(io.StringIO()) as listed:
            search_main(["list"])
        self.assertEqual(listed.getvalue(), "family  3 pages\n")

    def test_choices_come_from_the_report_unless_pages_are_named(self):
        self.world.pages[f"{SITE}/docs/"] = article("docs", "/docs/x")
        self.run_command(f"{SITE}/docs/", "--path-prefix", "/docs/", "--max-depth", 1,
                         "--output", self.output)
        self.run_command("--resume", self.output, "--into", "family")
        scope, *_, limits = self.built[-1]
        self.assertEqual((scope.path_prefix, limits.max_depth), ("/docs/", 1))
        self.run_command(START, "--resume", self.output, "--into", "family", "--max-depth", 3)
        scope, *_, limits = self.built[-1]
        self.assertEqual((scope.path_prefix, limits.max_depth), ("/", 3))

    def test_unusable_reports(self):
        other = self.folder / "other.json"
        for text in ("", "[]", "{}", "[" * 100_000, '{"schema": "other"}',
                     '{"schema": "goreecloud.search.crawl-report/1"}'):
            other.write_text(text)
            with self.subTest(text=text[:20]):
                status, shown = self.run_command("--resume", other, "--into", "family")
                self.assertEqual(status, 2)
                self.assertIn("cannot be continued", shown)
        self.assertEqual(self.run_command("--resume", self.folder / "no", "--plan")[0], 2)
        self.crawl()
        self.assertEqual(load_report(self.output)["stopped"], "complete")
        self.assertEqual(self.run_command("--resume", self.output, "--plan",
                                          "--allow-http")[0], 2)
        self.assertEqual(len(self.built), 1)

    def test_a_collection_is_not_made_when_the_host_is_not_ready(self):
        with patch("cli.crawl.Library", side_effect=AssertionError):
            self.assertEqual(self.run_command(START, "--into", "family",
                                              build=RuntimeError("no sandbox"))[0], 2)
        self.assertFalse(Path(self.folder / ".local").exists())


if __name__ == "__main__":
    unittest.main()
