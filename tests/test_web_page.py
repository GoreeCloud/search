"""The web page: who gets in, what they see, and that nothing on it can act."""
import contextlib
import io
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote, urlencode

from cli.main import main
from federation.answer import ProviderError, WebAnswer, WebHit
from library.records import Harvest
from library.store import Library
from serving.http import Request
from serving.recent import Recent
from test_library import LATE, record
from test_web_search import FakeService, web
from webapp.application import WebPage
from webapp.habits import Habits
from webapp.people import People, PeopleError
from webapp.seen import INTRODUCTION, Seen
from webapp.server import Server

ROOT = Path(__file__).resolve().parents[1]
ANN, BEN = "a" * 64, "b" * 64
HOSTILE = "\"'><script>alert(1)</script><img src=x onerror=alert(1)>\x1b[31m\u202e$title &amp;"
VOID = {"meta", "link", "img", "input", "br"}
OUR_DRAWINGS = {("0 0 800 760", None, "true"), ("0 0 24 24", "glyph", "true"),
                (None, "stars-above", "true"), ("0 0 1600 100", "horizon", "true"),
                ("0 0 1600 360", "horizon", "true"), ("0 0 390 110", "gather", "true"),
                ("0 0 390 110", "gather moves", "true"), ("0 0 390 236", "look", "true"),
                ("0 0 390 236", "apart", "true")}


class Outline(HTMLParser):
    """Read a page strictly: tags must match, and nothing active may appear."""

    def __init__(self, content):
        super().__init__(convert_charrefs=True)
        self.open, self.tags, self.text, self.wrong = [], [], [], []
        self.feed(content.decode("utf-8"))
        self.close()
        if self.open:
            self.wrong.append(f"not closed: {self.open}")

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        names = [name for name, _ in attrs]
        if len(set(names)) != len(names):
            self.wrong.append(f"repeated attribute in {tag}")
        if tag == "script" and not (names == ["src", "defer"] and re.fullmatch(
                r"/app\.js\?v=[0-9a-f]{12}", dict(attrs)["src"])):
            self.wrong.append(tag)
        if tag in ("iframe", "object", "embed", "style", "base") or (
                tag == "svg" and (dict(attrs).get("viewbox"), dict(attrs).get("class"),
                                  dict(attrs).get("aria-hidden")) not in OUR_DRAWINGS):
            self.wrong.append(tag)
        for name, value in attrs:
            if name.startswith("on") or name == "style":
                self.wrong.append(name)
            if name in ("href", "src", "action") and not re.match(r"(https?://|/|#)", value or ""):
                self.wrong.append(f"{name}={value}")
        if tag not in VOID:
            self.open.append(tag)

    def handle_endtag(self, tag):
        if not self.open or self.open.pop() != tag:
            self.wrong.append(f"unexpected end of {tag}")

    def handle_data(self, data):
        self.text.append(data)

    def all(self, tag):
        return [attrs for found, attrs in self.tags if found == tag]


class PageCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.library = Library(self.folder / "library")
        for name, words in {"notes": "The river notes.", "secret": "The secret river."}.items():
            with self.library.open(name, create=True) as collection:
                collection.add(Harvest((record(1, words, f"Own {name}"),
                                        record(2, HOSTILE + " hostile", HOSTILE)), (), LATE))
        self.people = People(self.folder / "config/people.json")
        self.people.add("ann", ANN, ["notes"], web=True)
        self.people.add("ben", BEN, ["secret"], web=False)
        self.service = FakeService(WebAnswer(tuple(web("https://example.com/web"))))
        self.time = 0.0
        self.page = WebPage(self.library, self.people, "https://search.example.com/",
                            web=self.service, sign_in="https://auth.example.com/",
                            clock=lambda: self.time)

    def ask(self, method, target, form=None, *, account=ANN, drop=(), **headers):
        given = {"host": "search.example.com", "x-goreecloud-account": account,
                 "sec-fetch-site": "same-origin",
                 "content-type": "application/x-www-form-urlencoded",
                 **{name.replace("_", "-"): value for name, value in headers.items()}}
        body = form if type(form) is bytes else urlencode(form or {}).encode()
        given = {name: value for name, value in given.items() if name not in drop}
        reply = self.page.reply(Request(method, target, given, lambda: body))
        self.moved = reply.headers.get("Location", "")
        if self.moved.startswith("/results/"):
            self.assertEqual((reply.status, reply.content), (303, b""))
            reply = self.page.reply(Request("GET", self.moved, given, lambda: b""))
        self.assertIn("form-action 'self' https://auth.example.com",
                      reply.headers["Content-Security-Policy"])
        self.assertIn("script-src https://search.example.com/app.js; "
                      "worker-src https://search.example.com/worker.js; ",
                      reply.headers["Content-Security-Policy"])
        if "html" in reply.headers["Content-Type"]:
            self.outline = Outline(reply.content)
            self.assertEqual(self.outline.wrong, [])
        return reply

    def search(self, query, **options):
        fields = {"q": query, **options.pop("form", {})}
        return self.ask("POST", "/", fields, **options)

    @property
    def text(self):
        return " ".join("".join(self.outline.text).split())


class AccessTests(PageCase):
    def test_nobody_without_a_listed_account(self):
        for account, status in (("", 401), ("c" * 64, 403), ("ann", 403), (ANN + "x", 403)):
            for method, target in (("GET", "/"), ("GET", "/help"), ("GET", "/pages/notes/1"),
                                   ("GET", "/?q=river"), ("POST", "/"), ("GET", "/none")):
                with self.subTest(account=account[:8], target=target):
                    reply = self.ask(method, target, {"q": "river"}, account=account)
                    self.assertEqual(reply.status, status)
                    # The way back may name what was asked for, but nothing else.
                    asked_for = quote(target, safe="").encode()
                    self.assertNotIn(b"notes", reply.content.replace(asked_for, b""))
        self.assertEqual(self.ask("GET", "/", drop=("x-goreecloud-account",)).status, 401)
        self.assertEqual(self.service.asked, [])

    def test_engines_have_the_names_people_know(self):
        hit = web("https://example.com/web")[0]
        self.service.answer = WebAnswer((replace(hit, engines=("yahoo", "some<engine>")),),
                                        ("google cse", "other"), ("asked too often", ""))
        self.search("river")
        for shown in ("Web: Yahoo", "Web: some<engine>",
                      "Did not answer: Google (asked too often), other."):
            self.assertIn(shown, self.text)

    def test_each_person_sees_only_their_collections(self):
        self.search("river")
        self.assertIn("Own notes", self.text)
        self.assertNotIn("Own secret", self.text)
        for target in ("/pages/secret/1", "/pages/absent/1", "/pages/notes/99"):
            missing = self.ask("GET", target)
            self.assertEqual(missing.status, 404)
        self.assertEqual(self.ask("GET", "/pages/secret/1").content,
                         self.ask("GET", "/pages/absent/1").content)
        self.assertEqual(self.ask("GET", "/pages/secret/1", account=BEN).status, 200)

    def test_a_removed_person_is_out_at_once(self):
        self.assertEqual(self.ask("GET", "/").status, 200)
        self.people.remove("ann")
        self.assertEqual(self.ask("GET", "/").status, 403)

    def test_the_web_needs_permission(self):
        self.assertEqual(self.search("river", account=BEN).status, 200)
        self.assertEqual(self.service.asked, [])
        self.assertIn("Own secret", self.text)
        self.ask("GET", "/", account=BEN)
        self.assertIn("Your words are sent nowhere", self.text)
        self.assertEqual(self.outline.all("fieldset"), [])

    def test_only_its_own_address_is_answered(self):
        from serving.http import Refused
        for host in ("", "evil.example.com", "search.example.com:8443", "localhost"):
            with self.assertRaises(Refused) as caught:
                self.ask("GET", "/", host=host)
            self.assertEqual(caught.exception.status, 421)

    def test_searches_from_other_websites_are_refused(self):
        for headers in ({"sec_fetch_site": "cross-site"}, {"sec_fetch_site": "same-site"},
                        {"sec_fetch_site": "none"}):
            self.assertEqual(self.search("river", **headers).status, 403)
        for origin, status in (("https://search.example.com", 200), ("null", 403), ("", 403),
                               ("https://evil.example.com", 403)):
            self.assertEqual(self.search("river", drop=("sec-fetch-site",),
                                         origin=origin).status, status)

    def test_a_damaged_list_lets_nobody_in(self):
        (self.folder / "config/people.json").write_text("{")
        self.assertEqual(self.ask("GET", "/").status, 503)
        self.assertNotIn("people.json", self.text)


class PageTests(PageCase):
    def test_the_first_page_explains_what_is_sent(self):
        self.assertEqual(self.ask("GET", "/").status, 200)
        self.assertIn("your words go to searxng.example.com", self.text)
        self.assertEqual([a["value"] for a in self.outline.all("input") if a["type"] == "radio"],
                         ["everything", "own"])

    def test_results_from_both(self):
        self.service.answer = WebAnswer((WebHit("https://example.com/1", "Web", "Web",
                                                "2026-12-01T10:00:00", ("alpha",)),), ("gamma",))
        self.assertEqual(self.search("river").status, 200)
        self.assertIn("1 result", self.text)
        for words in ("Own notes", "My page in notes", "Web: alpha", "2026-12-01", "gamma"):
            self.assertIn(words, self.text)
        links = [a["href"] for a in self.outline.all("a")]
        self.assertIn("/pages/notes/1", links)
        self.assertEqual(self.ask("GET", "/pages/notes/1").status, 200)
        self.assertIn("The river notes.", self.text)

    def test_only_my_pages_sends_nothing(self):
        self.search("river", form={"where": "own"})
        self.assertEqual(self.service.asked, [])
        self.assertIn("Own notes", self.text)
        chosen = [a["value"] for a in self.outline.all("input") if "checked" in a]
        self.assertEqual(chosen, ["own"])
        self.assertEqual(self.search("-river", form={"where": "own"}).status, 400)

    def test_a_link_with_the_words_works_too(self):
        self.assertEqual(self.ask("GET", "/?q=river+bank&page=2",
                                  sec_fetch_site="cross-site").status, 200)
        self.assertEqual(self.service.asked, [("river bank", 2)])

    def test_more_results(self):
        self.search("river")
        hidden = {a["name"]: a["value"] for a in self.outline.all("input")
                  if a["type"] == "hidden"}
        self.assertEqual(hidden, {"q": "river", "where": "everything", "page": "2"})
        self.service.answer = WebAnswer()
        self.search("river", form={"page": "2"})
        self.assertIn("Nothing found", self.text)
        with self.library.open("notes") as collection:
            collection.add(Harvest(tuple(record(i, "river") for i in range(10, 25)), (), LATE))
        self.search("river", form={"where": "own"})
        self.assertIn("More results", self.text)

    def test_own_pages_when_the_web_fails(self):
        self.service.answer = ProviderError("timeout")
        self.assertEqual(self.search("river").status, 200)
        self.assertIn("The web could not be searched.", self.text)
        self.assertIn("Own notes", self.text)

    def test_a_collection_that_cannot_be_read(self):
        (self.folder / "library/notes.sqlite3").write_bytes(b"damaged" * 999)
        self.assertEqual(self.search("river").status, 200)
        self.assertIn("Not searched: notes", self.text)
        self.assertEqual(self.ask("GET", "/pages/notes/1").status, 503)

    def test_hostile_text_stays_text(self):
        self.service.answer = WebAnswer((WebHit("https://example.com/w?a=1&b='", HOSTILE, HOSTILE,
                                                HOSTILE, (HOSTILE,)),), (HOSTILE,))
        self.assertEqual(self.search(HOSTILE).status, 200)
        self.assertIn("<script>alert(1)</script>", self.text)
        self.assertIn("$title", self.text)
        self.assertNotIn("\x1b", self.text)
        self.assertNotIn("\u202e", self.text)
        self.ask("GET", "/pages/notes/2")
        self.assertIn("<script>alert(1)</script>", self.text)
        self.assertNotIn("\u202e", self.text)
        self.ask("GET", "/?" + urlencode({"q": HOSTILE}))

    def test_forms_are_strict(self):
        for form in (b"", b"x=1", b"q=a&q=b", b"q=a&x=1", b"q=a&page=0", b"q=a&page=11",
                     b"q=a&page=1.0", b"q=a&where=all", b"q=", b"q=%20", b"&&&&&&&&", b"q",
                     urlencode({"q": "a" * 513}).encode()):
            with self.subTest(form=form[:20]):
                self.assertEqual(self.ask("POST", "/", form).status, 400)
        self.assertEqual(self.search("a", content_type="application/json").status, 415)
        self.assertEqual(self.service.asked, [])

    def test_other_addresses_and_methods(self):
        for target in ("/none", "/help?x=1", "/search.css?x", "/../etc/passwd", "/pages/notes/0",
                       "/static/search.css", "/pages/notes/1?x", "/%2e%2e/people.json", "//",
                       "/GC-UI-LICENSE", "/pages/../notes/1"):
            with self.subTest(target=target):
                self.assertEqual(self.ask("GET", target).status, 404)
        for method, target in (("PUT", "/"), ("DELETE", "/pages/notes/1"), ("POST", "/help"),
                               ("HEAD", "/")):
            reply = self.ask(method, target)
            self.assertEqual((reply.status, reply.headers["Allow"]), (405, "GET"))
        for target, kind in (("/icon.svg", "image/svg+xml"), ("/tokens.css", "text/css"),
                             ("/search.css", "text/css")):
            reply = self.ask("GET", target)
            self.assertEqual(reply.status, 200)
            self.assertIn(kind, reply.headers["Content-Type"])

    def test_nothing_is_kept_by_the_browser(self):
        for target in ("/", "/?q=river", "/pages/notes/1"):
            headers = self.ask("GET", target).headers
            self.assertEqual((headers["Cache-Control"], headers["Referrer-Policy"]),
                             ("no-store", "same-origin"))

    def test_rates(self):
        for _ in range(30):
            self.assertEqual(self.search("river").status, 200)
        reply = self.search("river")
        self.assertEqual((reply.status, reply.headers["Retry-After"]), (429, "60"))
        self.assertEqual(self.ask("GET", "/").status, 200)
        self.assertEqual(self.search("river", account=BEN).status, 200)
        for _ in range(300):
            last = self.ask("GET", "/help")
        self.assertEqual(last.status, 429)
        self.time = 60.0
        self.assertEqual(self.search("river").status, 200)


class GoingBackTests(PageCase):
    def open(self, target, **options):
        return self.ask("GET", target, **options)

    def test_going_back_does_not_search_again(self):
        first = self.search("river").content
        for _ in range(3):
            again = self.open(self.moved_to)
            self.assertEqual((again.status, again.content), (200, first))
            self.assertEqual(again.headers["Cache-Control"], "no-store")
        self.assertEqual(len(self.service.asked), 1)

    def search(self, *arguments, **options):
        reply = super().search(*arguments, **options)
        self.moved_to = self.moved
        return reply

    def test_the_address_does_not_hold_the_words(self):
        self.search("river")
        self.assertRegex(self.moved, r"^/results/[\w-]{22}$")
        self.ask("GET", "/?q=river")
        self.assertRegex(self.moved, r"^/results/[\w-]{22}$")
        self.assertNotEqual(self.moved, self.moved_to)

    def test_only_the_same_person_may_open_them(self):
        self.search("river")
        for account, status in ((BEN, 404), ("", 401), ("c" * 64, 403)):
            reply = self.open(self.moved_to, account=account)
            self.assertEqual(reply.status, status)
            self.assertNotIn(b"river", reply.content)
        self.assertEqual(self.open("/results/" + "a" * 22).status, 404)
        self.assertEqual(self.open(self.moved_to).status, 200)
        self.assertEqual(self.open(self.moved_to + "?a=1").status, 404)

    def test_other_permissions_end_them(self):
        self.search("river")
        self.people.add("ann", ANN, [], web=True)
        self.assertEqual(self.open(self.moved_to).status, 404)

    def test_they_are_forgotten(self):
        self.search("river")
        self.time = 3599
        self.assertEqual(self.open(self.moved_to).status, 200)
        self.time = 3600
        self.assertEqual(self.open(self.moved_to).status, 404)
        self.assertIn("Search again", self.text)
        self.search("river")
        self.time += 3600
        self.page.tidy()
        self.assertEqual((self.page._results._entries, self.page._answers._entries), ({}, {}))

    def test_the_web_is_asked_once_in_ten_minutes(self):
        for _ in range(2):
            self.search("river")
            self.assertIn("https://example.com/web", self.outline_links())
        self.assertEqual(len(self.service.asked), 1)
        self.search("river", form={"page": "2"})
        self.search("River")
        self.assertEqual(len(self.service.asked), 3)
        self.people.add("ben", BEN, ["secret"], web=True)
        self.search("river", account=BEN)
        self.assertEqual(len(self.service.asked), 4)
        self.time = 600
        self.search("river")
        self.assertEqual(len(self.service.asked), 5)

    def outline_links(self):
        return [link["href"] for link in self.outline.all("a")]

    def test_own_pages_are_always_searched_again(self):
        self.search("glacier")
        self.assertNotIn("Own glacier", self.text)
        with self.library.open("notes") as collection:
            collection.add(Harvest((record(9, "A glacier.", "Own glacier"),), (), LATE))
        self.search("glacier")
        self.assertIn("Own glacier", self.text)
        self.assertEqual(len(self.service.asked), 1)

    def test_an_incomplete_answer_is_not_kept(self):
        hits = tuple(web("https://example.com/web"))
        for answer in (WebAnswer(hits, ("engine",)), WebAnswer(), ProviderError("timeout")):
            self.service.asked.clear()
            self.service.answer = answer
            self.search("stone")
            self.search("stone")
            self.assertEqual(len(self.service.asked), 2, answer)


class RecentTests(unittest.TestCase):
    def test_places_and_time(self):
        now = [0.0]
        recent = Recent(10, 2, lambda: now[0])
        for name in "abc":
            recent.put(name, name.upper())
            now[0] += 1
        self.assertEqual([recent.get(name) for name in "abc"], [None, "B", "C"])
        recent.put("b", "new")
        recent.put("d", "D")
        self.assertEqual([recent.get(name) for name in "bcd"], ["new", None, "D"])
        now[0] += 10
        self.assertEqual([recent.get(name) for name in "bd"], [None, None])
        recent.put("e", "E")
        now[0] += 10
        recent.expire()
        self.assertEqual(recent._entries, {})
        recent.put("e", "E")
        recent.clear()
        self.assertIsNone(recent.get("e"))


class AccessibilityTests(PageCase):
    def pages(self):
        yield "start", self.ask("GET", "/")
        yield "results", self.search("river")
        yield "page", self.ask("GET", "/pages/notes/1")
        yield "help", self.ask("GET", "/help")
        yield "problem", self.ask("GET", "/none")

    def test_structure(self):
        for name, _ in self.pages():
            with self.subTest(page=name):
                outline = self.outline
                self.assertEqual(outline.all("html")[0]["lang"], "en")
                self.assertEqual((len(outline.all("main")), len(outline.all("title"))), (1, 1))
                self.assertLessEqual(len(outline.all("h1")), 1)
                ids = [a["id"] for _, a in outline.tags if "id" in a]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertEqual(outline.all("a")[0]["href"], "#content")
                labelled = {a.get("for") for a in outline.all("label")}
                for field in outline.all("input"):
                    if field["type"] in ("search", "text"):
                        self.assertIn(field["id"], labelled)
                self.assertTrue(all("alt" in image for image in outline.all("img")))
                self.assertNotIn("user-scalable", outline.all("meta")[1]["content"])

    def test_contrast(self):
        styles = ((ROOT / "webapp/static/tokens.css").read_text()
                  + (ROOT / "webapp/static/search.css").read_text())
        light = dict(re.findall(r"(--gc-[\w-]+):\s*(#[0-9a-fA-F]{3,6})\b",
                                styles[:styles.index('data-gc-accent="iris"')]))
        own = (ROOT / "webapp/static/search.css").read_text().split("@media")
        dark = dict(re.findall(r"(--gc-[\w-]+):\s*(#[0-9a-fA-F]{3,6})\b",
                               styles[styles.index('[data-gc-theme="auto"], '):
                                      styles.index('[data-gc-theme="auto"][data-gc-accent="iris"]')]))
        colors = r"(--gc-[\w-]+):\s*(#[0-9a-fA-F]{3,6})\b"
        light |= dict(re.findall(colors, own[0]))
        dark |= dict(re.findall(colors, own[1]))

        def luminance(color):
            color = color[1:] if len(color) == 7 else "".join(c * 2 for c in color[1:])
            parts = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            parts = [p / 12.92 if p <= .04045 else ((p + .055) / 1.055) ** 2.4 for p in parts]
            return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]
        for theme in (light, dark):
            for front, back, least in (
                ("text", "canvas", 7), ("text", "surface", 7), ("text-soft", "canvas", 4.5),
                ("brand", "canvas", 4.5), ("on-brand", "brand", 4.5), ("positive", "canvas", 4.5),
                ("on-brand-container", "brand-container", 4.5), ("warning", "surface", 4.5),
                ("negative", "surface", 4.5), ("outline", "canvas", 3),
                ("negative", "canvas", 4.5), ("focus-ring", "canvas", 3),
            ):
                first, second = sorted((luminance(theme[f"--gc-{front}"]),
                                        luminance(theme[f"--gc-{back}"])))
                with self.subTest(front=front, back=back, dark=theme is dark):
                    self.assertGreaterEqual((second + .05) / (first + .05), least)


class AnimationTests(PageCase):
    """The lens belongs to Search alone. It never holds back a result or moves against a wish."""

    def drawings(self):
        return [a["class"] for a in self.outline.all("svg") if a.get("viewbox", "").startswith("0 0 390")]

    def test_it_gathers_on_the_first_list_only(self):
        self.service.answer = WebAnswer(tuple(
            WebHit(f"https://example.com/{n}", "Web", "Web", None, ("alpha",)) for n in range(12)), ())
        self.search("river")
        self.assertEqual(self.drawings(), ["gather moves"])
        self.search("river", form={"where": "everything", "page": "2"})
        self.assertEqual(self.drawings(), ["gather"])

    def test_it_looks_around_when_nothing_is_found(self):
        self.service.answer = WebAnswer((), ())
        self.search("zzzz")
        self.assertIn("Nothing found", self.text)
        self.assertEqual(self.drawings(), ["look"])

    def test_other_pages_stay_still(self):
        for address in ("/", "/help", "/pages/notes/1"):
            with self.subTest(address=address):
                self.ask("GET", address)
                self.assertEqual(self.drawings(), [])

    def test_nothing_moves_for_people_who_want_less_movement(self):
        styles = (ROOT / "webapp/static/search.css").read_text()
        start = styles.index("@media (prefers-reduced-motion: no-preference) {")
        end = styles.index("\n}\n", start)
        outside = styles[:start] + styles[end:]
        self.assertRegex(styles[start:end], r"animation: gather-lens(?s:.*)animation: reach-right")
        self.assertNotRegex(outside, r"animation(-name)?\s*:|transition\s*:")
        # Every animation ends in the finished picture, after one or two turns.
        self.assertNotRegex(styles, r"infinite|forwards|\bboth\b|(?m:^\s*(to|100%)\s*\{)")


class PeopleTests(PageCase):
    def test_refusals(self):
        for name, account in (("Ann", ANN), ("", ANN), ("x", "short"), ("x", "a b" * 9),
                              ("x", ANN)):
            with self.assertRaises(PeopleError):
                self.people.add(name, account, [], web=False)
        with self.assertRaises(PeopleError):
            self.people.remove("nobody")
        self.people.add("ann", ANN, [], web=False)
        self.assertEqual(self.people.recognize(ANN).collections, ())
        self.assertEqual((self.folder / "config/people.json").stat().st_mode & 0o777, 0o600)

    def test_damaged_lists_are_refused(self):
        path = self.folder / "config/people.json"
        good = json.loads(path.read_text())
        entry = good["people"]["ann"]
        for people in ([], {"ann": {}}, {"ann": {**entry, "web": 1}}, {"A": entry},
                       {"ann": {**entry, "account": ""}}, {"ann": {**entry, "collections": "x"}},
                       {"ann": {**entry, "collections": [1]}}, {"ann": entry, "eve": entry}):
            path.write_text(json.dumps({**good, "people": people}))
            with self.subTest(people=str(people)[:50]), self.assertRaises(PeopleError):
                self.people.recognize(ANN)
        path.write_text(json.dumps({**good, "schema": "x"}))
        with self.assertRaises(PeopleError):
            self.people.everyone()


class SocketTests(PageCase):
    def setUp(self):
        super().setUp()
        self.private = self.folder / "socket"
        self.private.mkdir(mode=0o700)
        self.path = self.private / "search.sock"

    def serve(self):
        server, stopped = Server(self.page, self.path), threading.Event()
        serving = threading.Thread(target=server.serve_until, args=(stopped.is_set,))
        serving.start()
        self.addCleanup(serving.join)
        self.addCleanup(stopped.set)
        return server

    def raw(self, *lines, body=b""):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(self.path))
            client.sendall("\r\n".join((*lines, "", "")).encode() + body)
            received = b""
            while part := client.recv(65_536):
                received += part
        return received

    def test_a_request_through_the_socket(self):
        server = self.serve()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        lines = ("GET / HTTP/1.1", "Host: search.example.com", f"X-GoreeCloud-Account: {ANN}")
        self.assertIn(b" 200 ", self.raw(*lines).splitlines()[0])
        self.assertIn(b" 400 ", self.raw(*lines, f"X-GoreeCloud-Account: {BEN}").splitlines()[0])
        self.assertIn(b" 421 ", self.raw("GET / HTTP/1.1", "Host: x").splitlines()[0])
        self.assertIn(b" 400 ", self.raw("nonsense").splitlines()[0])
        body = b"q=river&where=own"
        self.assertEqual(self.page._results._entries, {})
        found = self.raw("POST / HTTP/1.1", *lines[1:], "Sec-Fetch-Site: same-origin",
                         "Content-Type: application/x-www-form-urlencoded",
                         f"Content-Length: {len(body)}", body=body)
        self.assertIn(b" 303 ", found.splitlines()[0])
        address = re.search(rb"Location: (/results/\S+)", found)[1].decode()
        self.assertIn(b"Own notes", self.raw(f"GET {address} HTTP/1.1", *lines[1:]))
        self.assertEqual(len(self.page._results._entries), 1)
        self.time = 3600
        for _ in range(100):  # Nobody asks for anything now.
            if not self.page._results._entries:
                break
            time.sleep(0.05)
        self.assertEqual(self.page._results._entries, {})
        with patch.object(WebPage, "reply", side_effect=RuntimeError("private detail")), \
                contextlib.redirect_stderr(io.StringIO()) as errors:
            broken = self.raw(*lines)
        self.assertIn(b" 500 ", broken.splitlines()[0])
        self.assertNotIn(b"private detail", broken)
        self.assertEqual(errors.getvalue(), "A request failed: RuntimeError\n")
        self.doCleanups()
        server.server_close()
        self.assertFalse(self.path.exists())

    def test_the_folder_must_be_private(self):
        self.private.chmod(0o755)
        with self.assertRaises(ValueError):
            Server(self.page, self.path)
        self.private.chmod(0o700)
        link = self.folder / "link"
        link.symlink_to(self.private)
        with self.assertRaises(ValueError):
            Server(self.page, link / "search.sock")

    def test_leftovers(self):
        with socket.socket(socket.AF_UNIX) as old:
            old.bind(str(self.path))
        Server(self.page, self.path).server_close()
        self.path.write_text("mine")
        with self.assertRaises(OSError):
            Server(self.page, self.path)
        self.assertEqual(self.path.read_text(), "mine")

    def test_page_addresses(self):
        for address in ("http://search.example.com/", "https://search.example.com/x",
                        "https://10.0.0.1/", "search.example.com"):
            with self.assertRaises(ValueError):
                WebPage(self.library, self.people, address)


class CommandTests(PageCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        config = self.folder / ".config/goreecloud/search"
        config.mkdir(parents=True)
        (config / "settings.toml").write_text(f'collections = "{self.folder}/library"\n')
        self.path = self.folder / "socket/search.sock"
        self.path.parent.mkdir(mode=0o700)
        self.where = ("--socket", self.path, "--address", "https://search.example.com/")
        for change in (patch.dict(os.environ, {"HOME": str(self.folder)}),
                       patch("cli.units.systemctl",
                             new=lambda *words: self.calls.append(words) or ""),
                       patch("cli.site.START_CHECKS", 1)):
            change.start()
            self.addCleanup(change.stop)

    def run_site(self, *arguments):
        shown, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(shown), contextlib.redirect_stderr(errors):
            try:
                status = main(["site", *map(str, arguments)])
            except SystemExit as stop:
                status = stop.code
        self.shown, self.errors = shown.getvalue(), errors.getvalue()
        return status

    def test_people(self):
        self.run_site()
        self.assertIn("Nobody may use it yet.", self.shown)
        self.assertEqual(self.run_site("person", "add", "ann", "--account", ANN, "--read", "notes",
                                       "--web"), 0)
        self.run_site()
        self.assertIn("ann  may read notes and search the web", self.shown)
        for arguments in (("person", "add", "eve", "--account", BEN, "--read", "absent"),
                          ("person", "add", "eve", "--account", "x"), ("person", "remove", "eve"),
                          ("person",), ("run",), ("on", "--socket", "x")):
            self.assertEqual(self.run_site(*arguments), 2)
        self.assertEqual(self.run_site("person", "remove", "ann"), 0)

    def test_removing_a_person_forgets_what_they_have_seen(self):
        seen = Seen(self.folder / ".local/state/goreecloud/search/seen.json")
        habits = Habits(self.folder / ".local/state/goreecloud/search/habits.json")
        for name, account in (("ann", ANN), ("ben", BEN)):
            self.assertEqual(self.run_site("person", "add", name, "--account", account), 0)
            seen.add(account, INTRODUCTION)
            habits.turn(account, True)
        self.assertEqual(self.run_site("person", "remove", "ann"), 0)
        self.assertFalse(seen.has(ANN, INTRODUCTION))
        self.assertTrue(seen.has(BEN, INTRODUCTION))
        self.assertEqual((habits.of(ANN).on, habits.of(BEN).on), (False, True))

    def test_another_account_keeps_the_settings(self):
        seen = Seen(self.folder / ".local/state/goreecloud/search/seen.json")
        habits = Habits(self.folder / ".local/state/goreecloud/search/habits.json")
        new = "9f3c1e52-0000-4000-8000-1234567890ab"
        self.run_site("person", "add", "ann", "--account", ANN, "--read", "notes", "--web")
        self.run_site("person", "add", "ben", "--account", BEN)
        self.assertEqual(self.run_site("person", "move", "ann", "--account", new), 0)  # Nothing kept yet.
        self.assertEqual(self.run_site("person", "move", "ann", "--account", ANN), 0)
        seen.add(ANN, INTRODUCTION)
        habits.turn(ANN, True)
        for arguments in (("ann", BEN), ("eve", new), ("ann", "x")):
            self.assertEqual(self.run_site("person", "move", arguments[0], "--account", arguments[1]), 2)
        self.assertEqual((seen.has(ANN, INTRODUCTION), habits.of(ANN).on), (True, True))
        for _ in range(2):  # Repeating it changes nothing.
            self.assertEqual(self.run_site("person", "move", "ann", "--account", new), 0)
            self.assertEqual((seen.has(new, INTRODUCTION), habits.of(new).on), (True, True))
            self.assertEqual((seen.has(ANN, INTRODUCTION), habits.of(ANN).on), (False, False))
        self.run_site()
        self.assertIn("ann  may read notes and search the web", self.shown)

    def test_the_background_service(self):
        self.assertEqual(self.run_site("on", *self.where), 2)
        self.assertIn("Install Search first", self.errors)
        command = self.folder / ".local/bin/gc-search"
        command.parent.mkdir(parents=True)
        command.touch(0o700)
        self.assertEqual(self.run_site("on", *self.where), 2)
        self.assertIn("did not start", self.errors)
        with socket.socket(socket.AF_UNIX) as served:
            served.bind(str(self.path))
            self.assertEqual(self.run_site("on", *self.where, "--sign-in",
                                           "https://auth.example.com/"), 0)
        unit = self.folder / ".config/systemd/user/goreecloud-search-site.service"
        self.assertIn(f"site run --socket={self.path} --address=https://search.example.com/"
                      " --sign-in=https://auth.example.com/\n", unit.read_text())
        self.assertEqual(self.run_site("off"), 0)
        self.assertFalse(unit.exists())

    def test_unusual_values_never_reach_the_unit(self):
        command = self.folder / ".local/bin/gc-search"
        command.parent.mkdir(parents=True)
        command.touch(0o700)
        for value in ("https://search.example.com/%h", "https://search.example.com/ x",
                      "https://search.example.com/\nExecStartPre=/x", "http://search.example.com/"):
            self.assertEqual(self.run_site("on", "--socket", self.path, "--address", value), 2)
        for path in ("/tmp/a b/x", "/tmp/%h/x", "/tmp/$HOME/x", "/tmp/'x", "/tmp/x\nUser=root"):
            self.assertEqual(self.run_site("on", "--socket", path, "--address",
                                           "https://search.example.com/"), 2)
        self.assertEqual(self.calls, [])

    def visit(self, target):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(self.path))
            client.sendall(f"GET {target} HTTP/1.0\r\nHost: search.example.com\r\n"
                           f"X-GoreeCloud-Account: {ANN}\r\n\r\n".encode())
            received = b""
            while part := client.recv(65_536):
                received += part
        return received

    def test_serving_until_stopped(self):
        self.assertEqual(self.run_site("person", "add", "ann", "--account", ANN,
                                       "--websites", "chosen"), 0)
        state = self.folder / ".local/state/goreecloud/search"
        state.mkdir(parents=True, exist_ok=True)
        with subprocess.Popen([sys.executable, "-m", "cli.main", "site", "run",
                               *map(str, self.where)], cwd=ROOT, stderr=subprocess.PIPE,
                              text=True) as process:
            try:
                self.assertIn("Serving https://search.example.com/", process.stderr.readline())
                self.assertTrue(self.path.is_socket())
                self.assertIn(b"Location: /introduction\r\n", self.visit("/"))
                self.assertIn(b"turned off", self.visit("/websites"))
                self.assertIn(b"nothing is remembered", self.visit("/automatic"))
                (state / "crawls.on").touch()  # As a page in a container learns it.
                self.assertNotIn(b"turned off", self.visit("/websites"))
                process.send_signal(signal.SIGTERM)
                self.assertEqual((process.wait(timeout=10), process.stderr.read()), (0, ""))
            finally:
                process.kill()
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
