"""URL, destination, robots and content admission. Synthetic data only."""
import ast
import gzip
import random
import time
import unittest
import zlib
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path

from crawling.content import (ContentRejected, decode_body, html_as_utf8,
                              read_page)
from crawling.egress import (MAX_ANSWERS, Destination, EgressDenied,
                             EgressPolicy, is_public_address)
from crawling.robots import (MAX_ROBOTS_BYTES, parse_robots, rules_for_status)
from crawling.urls import (MAX_URL_LENGTH, UrlRejected, parse_url,
                           resolve_reference)

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = "93.184.215.14"


class UrlTests(unittest.TestCase):
    def assert_rejected(self, reason, raw):
        with self.subTest(reason=reason, raw=raw[:60]):
            with self.assertRaises(UrlRejected) as caught:
                parse_url(raw)
            self.assertEqual(caught.exception.reason, reason)

    def test_canonical_forms(self):
        for raw, expected in {
            "HTTPS://Docs.Example.COM": "https://docs.example.com/",
            "https://example.com.:443/a": "https://example.com/a",
            "http://example.com:80/": "http://example.com/",
            "https://example.com:8443/": "https://example.com:8443/",
            "https://example.com/a/./b/../c": "https://example.com/a/c",
            "https://example.com/a/%2e%2E/b": "https://example.com/b",
            "https://example.com/../../etc": "https://example.com/etc",
            "https://example.com/a/b/..": "https://example.com/a/",
            "https://example.com/%7euser/%c3%a9": "https://example.com/~user/%C3%A9",
            "https://example.com/caf\u00e9?q=\u00e9#part":
                "https://example.com/caf%C3%A9?q=%C3%A9",
            "https://example.com?q=1": "https://example.com/?q=1",
        }.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_url(raw).url, expected)

    def test_rejects_ambiguous_or_unsupported(self):
        for reason, values in {
            "unsupported_scheme": ("", "file:///etc/passwd", "ftp://example.com/",
                                   "gopher://example.com/", "//example.com/",
                                   "javascript:alert(1)", "https:example.com"),
            "forbidden_character": ("https://example.com/\r\nHost: a", " https://a.com",
                                    "https://example.com\\@evil.com/",
                                    "https://exam\tple.com/", "https://a.com/\x00"),
            "userinfo_present": ("https://user:pw@example.com/",
                                 "https://example.com@evil.com/"),
            "invalid_host": ("https:///path", "https://-a.com/", "https://a..com/",
                             "https://a_b.com/", "https://\u0435xample.com/",
                             "https://%65xample.com/", "https://example.com:/",
                             "https://example.com:99999999/",
                             f"https://{'a' * 64}.com/"),
            "invalid_port": ("https://example.com:0/", "https://example.com:65536/"),
            "invalid_percent_encoding": ("https://example.com/%zz",
                                         "https://example.com/?a=%2"),
            "too_long": ("https://example.com/" + "a" * MAX_URL_LENGTH,
                         "https://example.com/" + "\u00e9" * 900),
            "malformed": ("https://example.com/\ud800",),
        }.items():
            for raw in values:
                self.assert_rejected(reason, raw)

    def test_rejects_every_ip_literal_spelling(self):
        for host in ("127.0.0.1", "127.1", "2130706433", "0x7f000001", "0x7f.1",
                     "0177.0.0.1", "[::1]", "[::ffff:127.0.0.1]", "169.254.169.254",
                     "8.8.8.8", "1.1.1.1.", "a.0x"):
            self.assert_rejected("ip_literal_host", f"https://{host}/")

    def test_rejects_private_names(self):
        for host in ("db.internal", "nas.local", "x.localhost", "router.lan",
                     "a.home.arpa", "site.onion", "a.test", "b.example",
                     "localhost", "SRV.Internal."):
            self.assert_rejected("special_use_host", f"https://{host}/")
        self.assert_rejected("single_label_host", "https://intranetserver/")

    def test_references_are_revalidated(self):
        base = parse_url("https://example.com/a/b?x=1")
        for reference, expected in {
            "c": "https://example.com/a/c", "/d e": "https://example.com/d%20e",
            "?y": "https://example.com/a/b?y", "\n /f \n": "https://example.com/f",
            "//other.com/x": "https://other.com/x",
        }.items():
            with self.subTest(reference=reference):
                self.assertEqual(resolve_reference(base, reference).url, expected)
        for reference in ("javascript:alert(1)", "data:text/html,x", "\\\\evil.com",
                          "/\\evil.com", "//127.0.0.1/", "https://a@b.com/",
                          "mailto:a@b.com", "/a\nb", "x" * (MAX_URL_LENGTH + 1)):
            with self.subTest(reference=reference[:30]):
                with self.assertRaises(UrlRejected):
                    resolve_reference(base, reference)

    def test_canonicalization_is_stable_under_fuzzing(self):
        rng = random.Random(20261222)
        pieces = ["https://", "http://", "example.com", "a.b.com", "/", "..", ".",
                  "%2e", "%2F", "%41", "%", "?", "#", "@", ":", "443", "\\", " ",
                  "\u00e9", "[", "]", "&=", "~", "|", '"', "\n", "xn--", "127.0.0.1"]
        accepted = 0
        for _ in range(30_000):
            raw = rng.choice(pieces[:2]) + "".join(
                rng.choices(pieces, k=rng.randint(1, 8)))
            try:
                url = parse_url(raw)
            except UrlRejected:
                continue
            accepted += 1
            self.assertEqual(parse_url(url.url), url)
            self.assertTrue(url.url.isascii())
            self.assertNotRegex(url.url, r"[\s\\#]")
            self.assertFalse({"..", "."} & set(url.path.split("/")))
        self.assertGreater(accepted, 500)


class EgressTests(unittest.TestCase):
    DENIED = ("127.0.0.1", "127.255.255.254", "0.0.0.0", "10.0.0.1", "172.16.0.1",
              "172.31.255.255", "192.168.1.1", "169.254.169.254", "100.64.0.1",
              "100.127.255.255", "100.100.100.200", "192.0.0.192", "198.18.0.1",
              "203.0.113.5", "224.0.0.1", "255.255.255.255", "168.63.129.16",
              "::", "::1", "::ffff:127.0.0.1", "::ffff:8.8.8.8", "::127.0.0.1",
              "64:ff9b::7f00:1", "64:ff9b:1::1", "fe80::1", "fe80::1%eth0",
              "fc00::1", "fd00:ec2::254", "ff02::1", "2001::1", "2001:db8::1",
              "2002:7f00:1::", "3fff::1", "5f00::1")

    def admit(self, *answers, denied=()):
        return EgressPolicy(denied).admit("example.com", 443, lambda host: answers)

    def assert_denied(self, reason, *answers, denied=()):
        with self.assertRaises(EgressDenied) as caught:
            self.admit(*answers, denied=denied)
        self.assertEqual(caught.exception.reason, reason)

    def test_pins_a_public_address(self):
        self.assertEqual(self.admit(PUBLIC), Destination("example.com", 443, PUBLIC))
        self.assertEqual(self.admit("2606:4700::1111").address, "2606:4700::1111")

    def test_denies_non_public_addresses(self):
        for address in self.DENIED:
            with self.subTest(address=address):
                self.assert_denied("address_not_public", address)

    def test_one_private_answer_rejects_the_set(self):
        self.assert_denied("address_not_public", PUBLIC, "10.0.0.1")
        self.assert_denied("address_not_public", PUBLIC, "::1")

    def test_operator_networks_are_denied(self):
        self.assert_denied("address_not_public", PUBLIC, denied=("93.184.215.0/24",))
        self.admit(PUBLIC, denied=("2606:4700::/32",))

    def test_bad_answers(self):
        self.assert_denied("resolution_failed")
        self.assert_denied("invalid_answer", "not-an-address")
        self.assert_denied("invalid_answer", "0177.0.0.1")
        self.assert_denied("too_many_answers", *[PUBLIC] * (MAX_ANSWERS + 1))

        def failing(host):
            raise OSError("no such name")
        with self.assertRaises(EgressDenied):
            EgressPolicy().admit("example.com", 443, failing)

    def test_peer_must_match_the_pin(self):
        pinned = Destination("example.com", 443, "2606:4700::1")
        EgressPolicy.verify_peer(pinned, "2606:4700:0:0::1")
        for peer in ("127.0.0.1", "2606:4700::2", "", "example.com"):
            with self.subTest(peer=peer), self.assertRaises(EgressDenied):
                EgressPolicy.verify_peer(pinned, peer)

    def test_never_wider_than_the_standard_library(self):
        rng = random.Random(20261222)
        for _ in range(50_000):
            for address in (IPv4Address(rng.getrandbits(32)),
                            IPv6Address(rng.getrandbits(125) | 1 << 125)):
                if is_public_address(address):
                    self.assertTrue(address.is_global, address)


class RobotsTests(unittest.TestCase):
    def allowed(self, text, target):
        return parse_robots(text.encode()).allows(
            parse_url(f"https://example.com{target}"))

    def test_groups_and_precedence(self):
        text = ("User-agent: *\nDisallow: /\n\nUser-agent: other\n"
                "User-agent: GOREECLOUDSEARCH\nCrawl-delay: 4\nDisallow: /private\n"
                "Allow: /private/open\nDisallow: /*.pdf$\n")
        for target, expected in {"/": True, "/private": False, "/private/x": False,
                                 "/private/open/x": True, "/a/b.pdf": False,
                                 "/a/b.pdf?x": True}.items():
            with self.subTest(target=target):
                self.assertIs(self.allowed(text, target), expected)
        self.assertEqual(parse_robots(text.encode()).crawl_delay, 4.0)

    def test_encoding_differences_do_not_bypass_rules(self):
        self.assertFalse(self.allowed("User-agent: *\nDisallow: /caf\u00e9", "/caf%c3%a9"))
        self.assertFalse(self.allowed("User-agent: *\nDisallow: /%7Ea", "/~a"))
        self.assertFalse(self.allowed("\ufeffUser-agent: *\nDisallow: /", "/x"))

    def test_status_mapping(self):
        url = parse_url("https://example.com/x")
        for status, expected in {200: True, 404: True, 410: True, 401: False,
                                 403: False, 429: False, 500: False, 503: False,
                                 304: False}.items():
            with self.subTest(status=status):
                self.assertIs(rules_for_status(status, b"").allows(url), expected)

    def test_hostile_files_are_bounded(self):
        started = time.perf_counter()
        many = "".join(f"User-agent: a{i}\n" for i in range(8_000))
        self.assertTrue(parse_robots((many + "Disallow: /b\n" * 8_000).encode())
                        .unavailable)
        self.assertTrue(parse_robots(b"#" * (MAX_ROBOTS_BYTES + 1)).unavailable)
        wild = "User-agent: *\nDisallow: /" + "*a" * 1_000 + "b$\n"
        self.assertTrue(self.allowed(wild, "/" + "a" * 1_900))
        self.assertLess(time.perf_counter() - started, 5)

    def test_garbage_is_not_an_error(self):
        rng = random.Random(1)
        for _ in range(200):
            parse_robots(rng.randbytes(300)).allows(parse_url("https://example.com/"))


class ContentTests(unittest.TestCase):
    BASE = parse_url("https://example.com/dir/page")

    def assert_rejected(self, reason, call, *args):
        with self.assertRaises(ContentRejected) as caught:
            call(*args)
        self.assertEqual(caught.exception.reason, reason)

    def test_decoding_is_bounded(self):
        self.assertEqual(decode_body(gzip.compress(b"ok"), "GZIP", 10), b"ok")
        self.assertEqual(decode_body(b"ok", "", 2), b"ok")
        self.assert_rejected("body_too_large", decode_body, b"abc", "identity", 2)
        bomb = gzip.compress(b"\0" * 50_000_000)
        self.assertLess(len(bomb), 60_000)
        self.assert_rejected("body_too_large", decode_body, bomb, "gzip", 524_288)

    def test_bad_encodings(self):
        good = gzip.compress(b"hello")
        for body in (b"", b"plain", good[:-4], good + b"x", good + good,
                     zlib.compress(b"hello")):
            self.assert_rejected("invalid_encoding", decode_body, body, "gzip", 99)
        for coding in ("br", "zstd", "deflate", "gzip, gzip"):
            self.assert_rejected("unsupported_encoding", decode_body, good, coding, 99)

    def test_media_type_and_charset(self):
        self.assertEqual(html_as_utf8(b"<p>caf\xe9", 'text/html; charset="latin1"'),
                         "<p>caf\u00e9".encode())
        self.assertEqual(html_as_utf8("\ufeff<p>\u00e9".encode(), "text/html"),
                         "<p>\u00e9".encode())
        for reason, body, kind in (
            ("unsupported_media_type", b"x", ""),
            ("unsupported_media_type", b"x", "application/pdf"),
            ("unsupported_charset", b"x", "text/html; charset=utf-7"),
            ("invalid_charset", b"\xff", "text/html"),
            ("invalid_charset", b"a\0b", "text/html"),
            ("empty_body", b" \n", "text/html"),
        ):
            with self.subTest(reason=reason):
                self.assert_rejected(reason, html_as_utf8, body, kind)

    def read(self, html, header="", limit=100):
        return read_page(html.encode(), self.BASE, header, limit)

    def test_links(self):
        page = self.read('<a href="next">1</a><a href="/top#x">2</a><a>none</a>'
                         '<a rel="UGC NoFollow" href="/no">3</a>'
                         '<a href="javascript:x">4</a><a href="https://10.0.0.1/">5</a>')
        self.assertEqual([link.url for link in page.links],
                         ["https://example.com/dir/next", "https://example.com/top"])
        self.assertEqual(page.rejected, ["unsupported_scheme", "ip_literal_host"])

    def test_title(self):
        for html, title in {
            "<title> A\n  garden\t&amp; river </title><p>x": "A garden & river",
            "<title>a\x1b[31mb\u202ec\u200bd</title><p>x": "a [31mb c d", "<p>x": "",
            "<title></title><p>x": "", "<title>" + "ab " * 200 + "</title><p>x": "ab " * 99 + "ab",
            "<body><svg><title>icon</title></svg>": "",
        }.items():
            with self.subTest(html=html[:30]):
                self.assertEqual(self.read(html).title, title)

    def test_link_limit_and_base(self):
        page = self.read("<a href=/1></a><a href=/2></a><a href=/3></a>", limit=2)
        self.assertEqual(len(page.links), 2)
        self.assertEqual(page.rejected, ["link_limit"])
        page = self.read("<base href='https://other.com/z/'><a href=q></a>")
        self.assertEqual(page.links[0].url, "https://other.com/z/q")
        page = self.read("<base href='file:///'><a href=q></a>")
        self.assertEqual((page.links, page.rejected), ([], ["unsupported_scheme"]))

    def test_crawler_directives(self):
        for html, header, index, follow in (
            ("<p>x", "", True, True), ("<p>x", "noindex", False, True),
            ("<p>x", "otherbot: nofollow", True, False),
            ("<meta name=ROBOTS content='NOINDEX, NOFOLLOW'>", "", False, False),
            ("<meta name=goreecloudsearch content=none>", "", False, False),
            ("<meta name=description content='noindex'>", "", True, True),
        ):
            with self.subTest(html=html, header=header):
                page = self.read(html, header)
                self.assertEqual((page.index, page.follow), (index, follow))

    def test_degenerate_markup(self):
        for html in ("<!-- only a comment -->", "<", "<a" * 5_000, "<div>" * 20_000):
            with self.subTest(html=html[:20]):
                try:
                    self.read(html)
                except ContentRejected as error:
                    self.assertEqual(error.reason, "unparseable_html")


class NoNetworkCapabilityTests(unittest.TestCase):
    def test_package_imports_no_client(self):
        permitted = {"__future__", "adapters", "collections", "crawling",
                     "dataclasses", "datetime", "ipaddress", "lxml", "protego",
                     "re", "time", "types", "typing", "urllib", "zlib"}
        files = sorted((ROOT / "crawling").glob("*.py"))
        self.assertGreaterEqual(len(files), 5)
        for path in files:
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module]
                else:
                    continue
                for name in names:
                    with self.subTest(file=path.name, module=name):
                        self.assertIn(name.partition(".")[0], permitted)
                        self.assertNotEqual(name, "urllib.request")


if __name__ == "__main__":
    unittest.main()
