"""Before signing in, and the addresses that other apps open. Invented names and words."""
import json
import unittest
from base64 import urlsafe_b64encode
from urllib.parse import parse_qs, quote, urlsplit
from xml.etree import ElementTree

from test_web_page import PageCase

ORIGIN = "https://search.example.com"
RETURN = "/outpost.goauthentik.io/callback?X-authentik-auth-callback=true"


def state(redirect, **claims):
    """Make what the sign-in service sends back when nobody is signed in."""
    def part(value):
        return urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
    return f"{part({'alg': 'HS256'})}.{part({'redirect': redirect, **claims})}.c2lnbmF0dXJl"


class SignInCase(PageCase):
    def visit(self, target, *, signed_in=False, method="GET"):
        return self.ask(method, target, drop=() if signed_in else ("x-authentik-uid",))

    def button(self, target):
        """Return where somebody gets to after signing in."""
        reply = self.visit(target)
        self.assertEqual(reply.status, 401, target)
        address = [a["href"] for a in self.outline.all("a") if "primary" in a.get("class", "")]
        self.assertEqual(len(address), 1)
        start = urlsplit(address[0])
        self.assertEqual((start.scheme, start.netloc, start.path),
                         ("", "", "/outpost.goauthentik.io/start"))
        self.assertEqual(list(parse_qs(start.query)), ["rd"])
        return parse_qs(start.query)["rd"][0]


class SignInTests(SignInCase):
    def test_the_page_before_signing_in(self):
        self.assertEqual(self.button("/"), ORIGIN + "/")
        self.assertIn("GoreeCloud Search", self.text)
        self.assertIn("Search the web and the pages you keep.", self.text)
        reply = self.visit("/")
        self.assertIn(b"<svg", reply.content)
        self.assertNotIn(b"<script", reply.content)
        self.assertNotRegex(reply.content, rb"<(form|input)|style=|https?://(?!www.w3.org/)")
        self.assertIn("default-src 'none'", reply.headers["Content-Security-Policy"])
        self.assertEqual(reply.headers["Cache-Control"], "no-store")

    def test_a_search_goes_on_after_signing_in(self):
        for target in ("/search?q=two+words%26more", "/?q=two%20words", "/websites",
                       "/results/" + "a" * 22):
            self.assertEqual(self.button(target), ORIGIN + target)
            self.assertEqual("results of your search" in self.text, "?q=" in target, target)
            self.assertNotIn("two", self.text)
            answer = f"{RETURN}?error=login_required&error_description=x&state={state(ORIGIN + target)}"
            self.assertEqual(self.button(answer), ORIGIN + target)
            self.assertEqual("results of your search" in self.text, "?q=" in target, target)

    def test_only_a_search_is_called_one(self):
        self.assertEqual(self.button("/websites?x=1"), ORIGIN + "/websites?x=1")
        self.assertNotIn("results of your search", self.text)

    def test_nobody_is_led_elsewhere(self):
        for redirect in ("https://evil.example/", "https://search.example.com.evil.example/",
                         "https://search.example.com@evil.example/", "//evil.example/", "/",
                         ORIGIN, ORIGIN + "//evil.example/", ORIGIN + "/\\evil.example",
                         ORIGIN + "/outpost.goauthentik.io/sign_out", ORIGIN + "/a b",
                         ORIGIN + "/\n", ORIGIN + "/" + "a" * 2100, None, 7, ["x"], {}):
            self.assertEqual(self.button(f"{RETURN}&state={state(redirect)}"), ORIGIN + "/", redirect)
        for query in ("", "&state=", "&state=a.b.c", "&state=" + "a." * 40, "&state=%2e.%2e.%2e",
                      "&state=" + state("x").replace(".", "!"),
                      "&state=x." + urlsafe_b64encode(b"[" * 90000).decode().rstrip("=") + ".x",
                      "&state=x." + urlsafe_b64encode(b"\xff\xfe{}").decode().rstrip("=") + ".x"):
            self.assertEqual(self.button(RETURN + query), ORIGIN + "/", query[:40])
        for target in ("//evil.example/", "/outpost.goauthentik.io/start?rd=x", "/" + "a" * 2100):
            self.assertEqual(self.button(target), ORIGIN + "/", target[:40])
        hostile = '/?q="><script>alert(1)</script>'
        self.assertEqual(self.button(hostile), ORIGIN + hostile)
        self.assertNotIn(b"<script", self.visit(hostile).content)

    def test_only_the_page_and_its_files_without_signing_in(self):
        for name, kind in (("icon.svg", "image/svg+xml"), ("tokens.css", "text/css"),
                           ("search.css", "text/css"), ("opensearch.xml", "application/opensearch"),
                           ("favicon.ico", "image/x-icon"), ("apple-touch-icon.png", "image/png"),
                           ("icon-192.png", "image/png"), ("icon-512.png", "image/png"),
                           ("icon-maskable.png", "image/png"),
                           ("manifest.webmanifest", "application/manifest+json")):
            reply = self.visit("/" + name)
            self.assertEqual(reply.status, 200)
            self.assertTrue(reply.headers["Content-Type"].startswith(kind))
        for name in ("sign-in.svg", "../people.py", "GC-UI-LICENSE", "icon.svg?x=1"):
            self.assertEqual(self.visit("/" + name).status, 401)
        self.assertEqual(self.visit("/icon.svg", method="POST").status, 401)
        for method in ("POST", "HEAD", "PUT"):
            reply = self.visit("/search?q=x", method=method)
            self.assertEqual(reply.status, 401)
            self.assertNotIn(b"rd=", reply.content)
        self.assertEqual(self.service.asked, [])

    def test_a_changed_style_has_another_address(self):
        self.visit("/")
        styles = [a["href"] for a in self.outline.all("link") if a["rel"] == "stylesheet"]
        self.assertEqual(len(styles), 2)
        for address, name in zip(styles, ("tokens.css", "search.css"), strict=True):
            self.assertRegex(address, rf"^/{name}\?v=[0-9a-f]{{12}}$")
            self.assertEqual(self.visit(address).content, self.visit(f"/{name}").content)
            self.assertEqual(self.visit(address + "0").status, 401)

    def test_every_icon_for_the_home_screen_is_there(self):
        def size(address):
            content = self.visit(address).content
            self.assertEqual(content[:8], b"\x89PNG\r\n\x1a\n", address)
            return "x".join(str(int.from_bytes(content[at:at + 4], "big")) for at in (16, 20))

        page = self.visit("/")
        self.assertIn(b'<link rel="manifest" href="/manifest.webmanifest">', page.content)
        self.assertIn(b'<link rel="apple-touch-icon" href="/apple-touch-icon.png">', page.content)
        self.assertIn("manifest-src 'self'", page.headers["Content-Security-Policy"])
        self.assertEqual(size("/apple-touch-icon.png"), "180x180")
        manifest = json.loads(self.visit("/manifest.webmanifest").content)
        self.assertEqual((manifest["start_url"], manifest["scope"]), ("/", "/"))
        self.assertEqual({icon["purpose"] for icon in manifest["icons"]}, {"any", "maskable"})
        for icon in manifest["icons"]:
            self.assertEqual(size(icon["src"]), icon["sizes"])

    def test_the_wrong_account_is_told_so(self):
        reply = self.ask("GET", "/search?q=x", account="c" * 64)
        self.assertEqual(reply.status, 403)
        self.assertIn("This account may not use Search", self.text)
        self.assertEqual(self.service.asked, [])


class OtherAppsTests(SignInCase):
    """GoreeCloud Launcher opens ORIGIN/search?q=WORDS, and GoreeCloud Browser may do so too."""

    def test_the_address_that_launcher_opens(self):
        for words, sent in (("solar eclipse", "solar+eclipse"), ("a&b=c+d", "a%26b%3Dc%2Bd"),
                            ("caf\u00e9", quote("caf\u00e9"))):
            reply = self.visit(f"/search?q={sent}", signed_in=True)
            self.assertEqual(reply.status, 200)
            self.assertRegex(self.moved, r"^/results/[A-Za-z0-9_-]{22}$")
            self.assertEqual(self.service.asked[-1][0], words)
        self.assertEqual(self.visit("/search", signed_in=True).headers["Location"], "/")
        self.assertEqual(self.visit("/search?other=1", signed_in=True).status, 400)

    def test_browsers_can_offer_it(self):
        self.visit("/")
        self.assertIn("/opensearch.xml", [link["href"] for link in self.outline.all("link")])
        root = ElementTree.fromstring(self.visit("/opensearch.xml").content)
        url = root.find("{http://a9.com/-/spec/opensearch/1.1/}Url")
        self.assertEqual(url.get("template"), ORIGIN + "/search?q={searchTerms}")
        self.assertLessEqual(len(root[0].text), 16)


if __name__ == "__main__":
    unittest.main()
