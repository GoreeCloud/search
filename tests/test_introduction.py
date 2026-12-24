"""The introduction and the tips of the web page, once for each account."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from federation.answer import WebAnswer
from test_web_page import ANN, BEN, PageCase
from test_web_search import web
from test_websites import WebsiteCase
from webapp.application import WebPage
from webapp.seen import INTRODUCTION, RESULTS, SCHEMA, WEBSITES, Seen


class IntroductionCase(PageCase):
    def setUp(self):
        super().setUp()
        self.path = self.folder / "state/seen.json"
        self.seen = Seen(self.path)
        self.page = WebPage(self.library, self.people, "https://search.example.com/",
                            web=self.service, sign_in="https://auth.example.com/",
                            clock=lambda: self.time, seen=self.seen)

    def go(self, method, target, form=None, **options):
        """Return the status and where it leads."""
        reply = self.ask(method, target, form, **options)
        return reply.status, self.moved

    def links(self):
        return [a["href"] for a in self.outline.all("a")]

    def forms(self):
        return [a["action"] for a in self.outline.all("form")]


class FirstVisitTests(IntroductionCase):
    def test_from_the_first_visit_to_the_first_search(self):
        self.assertEqual(self.go("GET", "/"), (303, "/introduction"))
        self.ask("GET", "/introduction")
        self.assertIn("Step 1 of 3 Welcome to Search", self.text)
        self.assertIn(self.service.service, self.text)
        self.assertIn("/introduction/2", self.links())
        self.assertNotIn("/introduction/0", self.links())
        self.ask("GET", "/introduction/2")
        self.assertIn("Only my pages", self.text)
        self.assertTrue({"/introduction/1", "/introduction/3"} <= {*self.links()})
        self.ask("GET", "/introduction/3")
        self.assertIn("Step 3 of 3 Try it", self.text)
        self.assertNotIn("/introduction/4", self.links())
        self.assertEqual(self.go("GET", "/introduction/4")[0], 404)
        self.assertEqual(self.service.asked, [])
        self.search("river")
        self.assertIn("Own notes", self.text)
        self.assertEqual(self.go("GET", "/"), (200, ""))

    def test_skipping(self):
        self.addCleanup(os.umask, os.umask(0))
        for step in (1, 2, 3):
            self.ask("GET", f"/introduction/{step}")
            self.assertIn("/introduction/done", self.forms())
        self.assertEqual(self.go("POST", "/introduction/done"), (303, "/"))
        self.assertEqual(self.go("GET", "/"), (200, ""))
        self.assertEqual(json.loads(self.path.read_text()),
                         {"schema": SCHEMA, "accounts": {ANN: ["introduction"]}})
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    def test_each_account_has_its_own(self):
        self.go("POST", "/introduction/done")
        self.assertEqual(self.go("GET", "/", account=BEN), (303, "/introduction"))
        self.assertEqual(self.go("GET", "/introduction", account="c" * 64)[0], 403)
        self.assertEqual(self.go("POST", "/introduction/done", account="c" * 64)[0], 403)
        self.assertNotIn("c" * 64, self.path.read_text())

    def test_it_says_only_what_the_person_can_do(self):
        self.ask("GET", "/introduction", account=BEN)
        self.assertIn("Step 1 of 2", self.text)
        self.assertIn("Your words are sent nowhere", self.text)
        self.assertNotIn("Google", self.text)
        self.ask("GET", "/introduction/2", account=BEN)
        self.assertNotIn("Only my pages", self.text)
        self.assertEqual(self.outline.all("fieldset"), [])

    def test_a_search_from_elsewhere_comes_first(self):
        reply = self.ask("GET", "/?q=river")
        self.assertEqual(reply.status, 200)
        self.assertIn("Own notes", self.text)
        self.assertEqual(self.go("GET", "/"), (303, "/introduction"))

    def test_a_failed_search_does_not_end_it(self):
        self.assertEqual(self.go("POST", "/", {"q": ""})[0], 400)
        self.assertEqual(self.go("GET", "/"), (303, "/introduction"))

    def test_showing_it_again(self):
        self.go("POST", "/introduction/done")
        self.seen.add(ANN, RESULTS)
        self.seen.add(BEN, INTRODUCTION)
        self.ask("GET", "/help")
        self.assertIn("/introduction/again", self.forms())
        self.assertEqual(self.go("POST", "/introduction/again"), (303, "/introduction"))
        self.assertEqual(self.go("GET", "/"), (303, "/introduction"))
        self.search("river")
        self.assertIn("Tip:", self.text)
        self.assertEqual(self.go("GET", "/", account=BEN), (200, ""))

    def test_other_websites_cannot_change_it(self):
        for action in ("done", "again", "tip"):
            self.assertEqual(self.go("POST", f"/introduction/{action}",
                                     sec_fetch_site="cross-site")[0], 403)
            self.assertEqual(self.go("GET", f"/introduction/{action}")[0], 404)
        self.assertFalse(self.path.exists())

    def test_strange_requests(self):
        for target, form in (("done", {"x": "1"}), ("again", {"x": "1"}), ("tip", {}),
                             ("tip", {"name": "results"}),
                             ("tip", {"name": "introduction", "back": "/websites"}),
                             ("tip", {"name": "websites", "back": "/"}),
                             ("tip", {"name": "results", "back": "https://evil.example/"}),
                             ("tip", {"name": "results", "back": "//evil.example/results/" + "a" * 22}),
                             ("tip", {"name": "results", "back": "/results/" + "a" * 22 + "\n"}),
                             ("tip", {"name": "websites", "back": "/websites", "x": "1"})):
            with self.subTest(target=target, form=form):
                self.assertEqual(self.go("POST", f"/introduction/{target}", form), (400, ""))
        for target in ("/introduction/0", "/introduction/", "/introduction?x=1"):
            self.assertEqual(self.go("GET", target)[0], 404)
        self.assertFalse(self.path.exists())

    def test_without_it_nothing_changes(self):
        page = WebPage(self.library, self.people, "https://search.example.com/", web=self.service,
                       sign_in="https://auth.example.com/")
        with patch.object(self, "page", page):
            self.assertEqual(self.go("GET", "/"), (200, ""))
            self.assertEqual(self.go("GET", "/introduction")[0], 404)
            self.assertEqual(self.go("POST", "/introduction/done")[0], 405)
            self.ask("GET", "/help")
            self.assertNotIn("/introduction/again", self.forms())
            self.search("river")
            self.assertNotIn("Tip:", self.text)

    def test_structure(self):
        for step in (1, 2, 3):
            self.ask("GET", f"/introduction/{step}")
            outline = self.outline
            self.assertEqual(len(outline.all("h1")), 1)
            self.assertEqual([a["viewbox"] for a in outline.all("svg")][0], "0 0 800 760")
            self.assertIn(f"step {step} of 3", self.text)
            for button in outline.all("button"):
                self.assertEqual(button["type"], "submit")


class TipTests(IntroductionCase):
    def test_the_tip_for_results(self):
        self.search("river")
        address = self.moved or None
        self.assertIn("Tip: The labels below a result", self.text)
        self.assertIn("\u201cMy page\u201d opens", self.text)
        fields = {a["name"]: a.get("value") for a in self.outline.all("input")
                  if a["type"] == "hidden"}
        self.assertEqual(fields["back"], address)
        asked = len(self.service.asked)
        status, back = self.go("POST", "/introduction/tip", {"name": "results", "back": address})
        self.assertEqual((status, back), (200, address))  # The case follows the way back.
        self.assertNotIn("Tip:", self.text)
        self.assertIn("Own notes", self.text)
        self.assertEqual(len(self.service.asked), asked)
        self.search("river notes")
        self.assertNotIn("Tip:", self.text)

    def test_no_tip_without_results(self):
        self.service.answer = WebAnswer(())
        self.search("absent", form={"where": "own"})
        self.assertIn("Nothing found", self.text)
        self.assertNotIn("Tip:", self.text)

    def test_the_reason_of_a_silent_engine_is_shown(self):
        self.service.answer = WebAnswer(tuple(web("https://example.com/web")), ("beta", "<i>"),
                                        ("asked too often", ""))
        self.search("river")
        self.assertIn("Did not answer: beta (asked too often), <i>. The list may be shorter.",
                      self.text)

    def test_only_web_results(self):
        self.people.add("ann", ANN, [], web=True)
        self.search("river")
        self.assertIn("Tip:", self.text)
        self.assertNotIn("My page", self.text)


class WebsiteTipTests(WebsiteCase):
    def test_the_tip_for_websites(self):
        seen = Seen(self.folder / "seen.json")
        self.page = WebPage(self.library, self.people, "https://search.example.com/",
                            crawls=self.queue, crawls_are_on=lambda: self.is_on, seen=seen,
                            clock=lambda: 0.0)
        self.ask("GET", "/introduction/2")
        self.assertIn("/websites", [a["href"] for a in self.outline.all("a")])
        self.assertIn("use the search box", self.text)
        self.assertIn("Tip: Reading a website", self.listing())
        self.is_on = False
        self.assertNotIn("Tip:", self.listing())
        self.is_on = True
        reply = self.ask("POST", "/introduction/tip", name="websites", back="/websites")
        self.assertEqual((reply.status, reply.headers["Location"]), (303, "/websites"))
        self.assertNotIn("Tip:", self.listing())
        self.assertTrue(seen.has(ANN, WEBSITES))
        self.assertFalse(seen.has(ANN, INTRODUCTION))


class SeenTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state/seen.json"
        self.seen = Seen(self.path)

    def test_it_stays(self):
        self.assertFalse(self.seen.has(ANN, RESULTS))
        for name in (RESULTS, INTRODUCTION, RESULTS):
            self.seen.add(ANN, name)
        self.seen.add(BEN, WEBSITES)
        again = Seen(self.path)
        self.assertTrue(again.has(ANN, RESULTS) and again.has(ANN, INTRODUCTION))
        self.assertFalse(again.has(ANN, WEBSITES))
        again.forget(ANN)
        self.assertFalse(self.seen.has(ANN, RESULTS))
        self.assertTrue(self.seen.has(BEN, WEBSITES))
        self.assertEqual([path.name for path in self.path.parent.iterdir()], ["seen.json"])

    def test_a_damaged_file_never_stands_in_the_way(self):
        self.path.parent.mkdir()
        for text in ("", "{", "[]", "null", '{"schema": "x", "accounts": {}}',
                     json.dumps({"schema": SCHEMA, "accounts": []}),
                     json.dumps({"schema": SCHEMA, "accounts": {ANN: "results"}}),
                     json.dumps({"schema": SCHEMA, "accounts": {ANN: ["other"]}}),
                     json.dumps({"schema": SCHEMA, "accounts": {ANN: [[]]}})):
            with self.subTest(text=text):
                self.path.write_text(text)
                self.assertTrue(self.seen.has(BEN, INTRODUCTION))
                self.seen.add(BEN, INTRODUCTION)
                self.seen.forget(BEN)
                self.assertEqual(self.path.read_text(), text)

    def test_a_full_disk_does_not_bring_it_back(self):
        with patch("webapp.seen.os.replace", side_effect=OSError(28, "full")):
            self.seen.add(ANN, INTRODUCTION)
        self.assertTrue(self.seen.has(ANN, INTRODUCTION))
        self.assertFalse(self.seen.has(BEN, INTRODUCTION))
        self.seen.forget(ANN)
        self.assertFalse(self.seen.has(ANN, INTRODUCTION))


if __name__ == "__main__":
    unittest.main()
