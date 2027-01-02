"""What a device keeps for use without a connection. scripts/check-offline.py tries it in a browser."""
import json
import re
import unittest
from base64 import b64encode
from hashlib import sha256

from cli.site import _parser
from serving.http import Request
from test_web_page import Outline, PageCase
from webapp import offline
from webapp.application import WebPage


class OfflineTests(PageCase):
    def get(self, target, page=None, method="GET"):
        return (page or self.page).reply(
            Request(method, target, {"host": "search.example.com"}, lambda: b""))

    def kept(self, page=None):
        text = self.get("/worker.js", page).content.decode()
        return json.loads(re.search(r"^const FILES = (\{.*?^\});", text, re.M | re.S)[1])

    def test_everything_kept_is_there_for_everybody_and_exactly_this_version(self):
        kept = self.kept()
        self.assertEqual([re.sub(r"\?v=[0-9a-f]{12}$", "", address) for address in kept],
                         ["/offline", "/tokens.css", "/search.css", "/app.js", "/icon.svg"])
        for address, integrity in kept.items():
            reply = self.get(address)  # Nobody is signed in.
            self.assertEqual(reply.status, 200, address)
            digest = b64encode(sha256(reply.content).digest()).decode()
            self.assertEqual(integrity, f"sha256-{digest}", address)

    def test_the_worker(self):
        reply = self.get("/worker.js")
        self.assertEqual(reply.status, 200)
        self.assertTrue(reply.headers["Content-Type"].startswith("text/javascript"))
        self.assertEqual(reply.headers["Cache-Control"], "no-cache")
        self.assertEqual(reply.headers["Content-Security-Policy"],
                         "default-src 'none'; connect-src 'self'; frame-ancestors 'none'")
        self.assertNotRegex(reply.content, rb"\$(VERSION|FILES)")
        self.assertRegex(reply.content, rb'(?m)^const CACHE = "search-[0-9a-f]{12}";$')
        self.assertEqual(self.get("/worker.js?x=1").status, 401)
        self.assertEqual(self.get("/worker.js", method="POST").status, 401)

    def test_the_page_is_never_shown_as_it_is(self):
        reply = self.get(offline.PAGE_ADDRESS)
        self.assertTrue(reply.headers["Content-Type"].startswith("text/plain"))
        self.assertEqual(reply.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.get("/offline").status, 401)

    def test_every_form_of_the_page_is_complete(self):
        page = offline.PAGE.decode()
        parts = re.findall(r"<!--if ([a-z]+)-->(.*?)<!--end-->", page, re.S)
        self.assertEqual({name for name, _ in parts},
                         {"offline", "silent", "search", "own", "page", "change"})
        self.assertFalse([part for _, part in parts if "<!--" in part], "parts inside parts")
        worker = self.get("/worker.js").content.decode()
        for name, _ in parts:
            self.assertIn(f'"{name}"', worker)
        for reason in ("offline", "silent"):
            for about in ({"search"}, {"search", "own"}, {"page"}, {"change"}):
                shown = re.sub(r"<!--if ([a-z]+)-->(.*?)<!--end-->", lambda part: part[2]
                               if part[1] in about | {reason} else "", page, flags=re.S)
                outline = Outline(shown.replace("%ADDRESS%", "/x").encode())
                self.assertEqual(outline.wrong, [], about)
                self.assertEqual(len(outline.all("h1")), 1)
                self.assertIn("apart", [svg["class"] for svg in outline.all("svg")])
                hidden = {field["name"]: field["value"] for field in outline.all("input")
                          if field["type"] == "hidden"}
                self.assertEqual(hidden, {"where": "own"} if "own" in about else {})

    def test_a_faulty_version_can_be_withdrawn(self):
        page = WebPage(self.library, self.people, "https://search.example.com/",
                       offline_is_withdrawn=True)
        content = self.get("/worker.js", page).content
        self.assertIn(b"registration.unregister()", content)
        self.assertNotIn(b'"fetch"', content)
        given = ["run", "--socket=/s", "--address=https://search.example.com/"]
        self.assertFalse(_parser().parse_args(given).withdraw_offline)
        self.assertTrue(_parser().parse_args([*given, "--withdraw-offline"]).withdraw_offline)


if __name__ == "__main__":
    unittest.main()
