"""Websites that a person keeps: from the form on the page to the saved text."""
import json
import re
import sqlite3
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from crawling.job import Response
from crawling.urls import UrlRejected
from crawls import queue as queues
from crawls.queue import Order, Queue
from library.records import Harvest
from library.store import Library
from library.websites import MAX_WEBSITES, choose
from serving.http import Request
from test_crawl_job import SITE, World, article
from test_library import LATE, record
from test_schedule import ScheduleCase
from test_web_page import ANN, BEN, HOSTILE, Outline
from webapp.application import WebPage
from webapp.people import People
from webapp.websites import owner

CAT = "c" * 64


class ChoiceTests(unittest.TestCase):
    def test_addresses_as_people_type_them(self):
        for typed, start, prefix in (
            ("example.org", "https://example.org/", "/"),
            (" Example.ORG/ ", "https://example.org/", "/"),
            ("http://example.org", "https://example.org/", "/"),
            ("https://example.org/docs", "https://example.org/docs", "/docs/"),
            ("example.org/docs/", "https://example.org/docs/", "/docs/"),
            ("example.org/docs/index.html", "https://example.org/docs/index.html", "/docs/"),
            ("example.org/wiki/Node.js", "https://example.org/wiki/Node.js", "/wiki/Node.js/"),
            ("example.org/index.PHP?a=1", "https://example.org/index.PHP?a=1", "/"),
        ):
            with self.subTest(typed=typed):
                choice = choose(typed)
                self.assertEqual((choice.start, choice.prefix), (start, prefix))
                self.assertTrue(choice.covers(start))
                Order("notes", (choice.start, choice.twin), choice.prefix)

    def test_other_text_is_refused(self):
        for typed in ("", " ", "words", "two words", "ftp://example.org/", "https://10.0.0.1/",
                      "localhost", "router.local", "javascript:alert(1)", "a@example.org",
                      "file:///etc/passwd", "https://u:p@example.org/", "//", "https://"):
            with self.subTest(typed=typed), self.assertRaises(UrlRejected):
                choose(typed)

    def test_twins_and_coverage(self):
        choice = choose("example.org/docs/")
        self.assertEqual(choice.twin, "https://www.example.org/docs/")
        self.assertEqual(choose(choice.twin).twin, choice.start)
        self.assertEqual(choose(choice.twin).name, choice.name)
        for url, inside in (("https://www.example.org/docs/a?b=/", True),
                            ("https://example.org/docs", True),
                            ("https://example.org/docsx", False), ("https://example.org/", False),
                            ("https://a.example.org/docs/", False),
                            ("https://example.org.evil.com/docs/", False)):
            self.assertEqual(choice.covers(url), inside, url)


class WebsiteCase(ScheduleCase):
    def setUp(self):
        super().setUp()
        change = patch("cli.jobs.PATIENCE", 0)
        change.start()
        self.addCleanup(change.stop)
        self.library = Library(self.folder / ".local/share/goreecloud/search")
        self.people = People(self.folder / ".config/goreecloud/search/people.json")
        self.people.add("ann", ANN, [], web=False, websites="chosen")
        self.people.add("ben", BEN, ["chosen"], web=False)
        self.queue = Queue(self.state)
        self.is_on = True
        self.page = WebPage(self.library, self.people, "https://search.example.com/",
                            crawls=self.queue, crawls_are_on=lambda: self.is_on,
                            clock=lambda: 0.0)

    def ask(self, method, target, *, account=ANN, headers=None, **form):
        given = {"host": "search.example.com", "x-goreecloud-account": account,
                 "sec-fetch-site": "same-origin",
                 "content-type": "application/x-www-form-urlencoded", **(headers or {})}
        reply = self.page.reply(Request(method, target, given, lambda: urlencode(form).encode()))
        if reply.headers.get("Location", "").startswith("/results/"):
            reply = self.page.reply(Request("GET", reply.headers["Location"], given, lambda: b""))
        if reply.content and "html" in reply.headers["Content-Type"]:
            self.outline = Outline(reply.content)
            self.assertEqual(self.outline.wrong, [])
        return reply

    @property
    def text(self):
        return " ".join("".join(self.outline.text).split())

    def listing(self):
        self.assertEqual(self.ask("GET", "/websites").status, 200)
        return self.text

    def add(self, address="example.com"):
        reply = self.ask("POST", "/websites/add", address=address)
        self.assertEqual((reply.status, reply.headers.get("Location")), (303, "/websites"),
                         reply.content)

    def do(self, action, number=1, **form):
        return self.ask("POST", f"/websites/{action}", id=number, **form)

    def run_jobs(self, **options):
        self.assertEqual(self.run_search("jobs", "run", **options), 0, self.errors)


class KeepingTests(WebsiteCase):
    def test_from_the_form_to_the_saved_text(self):
        self.assertIn("There are none yet.", self.listing())
        self.assertFalse(self.library.exists("chosen"))
        self.add()
        self.assertEqual(self.world.requests, [])
        self.assertIn("Waiting to be read", self.listing())
        self.assertIn("Check again", self.text)
        self.run_jobs()
        self.assertRegex(self.listing(), r"3 pages saved, read \w{3} \d+, \d{4}")
        self.assertNotIn("Check again", self.text)
        self.ask("GET", "/websites/1")
        self.assertNotIn("/websites/1", [a["href"] for a in self.outline.all("a")])
        links = [a["href"] for a in self.outline.all("a") if a["href"].startswith("/pages/")]
        self.assertEqual(len(links), 3)
        self.ask("GET", links[1])
        self.assertIn("synthetic river record", self.text)
        self.assertIn("Kept inmy websites", self.text)
        self.ask("POST", "/", q="river")
        self.assertIn("My page in my websites", self.text)

    def test_reading_again(self):
        self.add()
        self.run_jobs()
        self.world.pages[f"{SITE}/a"] = article("mountain")
        self.assertEqual(self.do("read").status, 303)
        self.assertEqual(self.do("read").status, 303)
        self.assertEqual(len([c for c in self.queue.latest() if c.state == "waiting"]), 1)
        self.run_jobs()
        self.ask("POST", "/", q="mountain")
        self.assertIn("1 result", self.text)

    def test_a_website_that_moves_to_its_twin(self):
        moved, get = "https://www.example.com", World.get
        self.world.pages = {url.replace(SITE, moved): page
                            for url, page in self.world.pages.items()}

        def redirect(world, destination, url, *arguments):
            if url.host == "example.com":
                return Response(301, {"location": moved + url.path}, b"", destination.address)
            return get(world, destination, url, *arguments)
        self.add()
        with patch.object(World, "get", redirect):
            self.run_jobs()
        self.assertIn("3 pages saved", self.listing())

    def test_the_scope_stays_below_the_address(self):
        self.world.pages[f"{SITE}/docs/"] = article("docs", "/docs/a", "/a")
        self.world.pages[f"{SITE}/docs/a"] = article("inside")
        self.add("example.com/docs/")
        self.run_jobs()
        self.assertIn("example.com/docs 2 pages saved", self.listing().replace("Address", ""))
        self.assertEqual(self.built[0][0].path_prefix, "/docs/")
        self.assertEqual((self.built[0][3].max_pages, self.built[0][3].max_seconds), (100, 900))

    def test_another_start_page_of_the_same_website(self):
        self.add("example.com/docs/index.html")
        self.add("www.example.com/docs/other.html")
        with self.library.open("chosen") as collection:
            self.assertEqual([site.choice.start for site in collection.websites()],
                             ["https://www.example.com/docs/other.html"])

    def test_a_collection_without_websites(self):
        with self.library.open("chosen", create=True) as collection:
            collection.add(Harvest((record(1, "x"),), (), LATE))
        self.assertIn("There are none yet.", self.listing())

    def test_what_went_wrong_is_said_in_words(self):
        for outcome, words in (("robots_disallowed", "does not allow programs"),
                               ("robots_unavailable", "could not be reached"),
                               ("http_error", "no such page"), ("no_text", "found no text"),
                               ("body_too_large", "too large"),
                               ("redirect_host_out_of_scope", "to another address"),
                               ("extraction_failed", "Try again later")):
            self.add()
            crawl = self.queue.claim()
            self.queue.note(crawl, {outcome: 1})
            self.queue.end(crawl, "failed", "complete", "/home/private")
            with self.subTest(outcome=outcome):
                self.assertIn(words, self.listing())
                self.assertNotIn("private", self.text)

    def test_the_usual_reason_is_given(self):
        self.add()
        crawl = self.queue.claim()
        self.queue.note(crawl, {"robots_unavailable": 1, "redirect_host_out_of_scope": 40})
        self.queue.end(crawl, "failed", "request_budget", "")
        self.assertIn("to another address", self.listing())
        self.assertNotIn("could not be reached", self.text)

    def test_other_endings(self):
        self.add()
        crawl = self.queue.claim()
        self.queue.note(crawl, {"extracted": 7})
        self.assertIn("Being read, 7 so far", self.listing())
        self.do("stop")
        self.assertIn("Stopping", self.listing())
        self.queue.end(crawl, "cancelled", "cancelled", "")
        self.assertIn("stopped before the end", self.listing())
        self.do("read")
        self.queue.end(self.queue.claim(), "finished", "page_budget", "")
        self.assertIn("the limit of 100 pages", self.listing())

    def test_stopping_a_waiting_one(self):
        self.add()
        self.do("stop")
        self.run_jobs()
        self.assertEqual(self.world.requests, [])

    def test_hostile_pages_stay_text(self):
        with self.library.open("chosen", create=True) as collection:
            collection.add(Harvest((record(1, "x", HOSTILE),), (), LATE))
        self.add()
        self.listing()
        self.ask("GET", "/websites/1")
        self.assertIn("<script>alert(1)</script>", self.text)
        self.do("remove")
        self.ask("POST", "/websites/add", address=HOSTILE)
        self.assertEqual(self.outline.all("input")[0]["value"],
                         HOSTILE.replace("\x1b", " ").replace("\u202e", " "))


class RemovingTests(WebsiteCase):
    def test_it_asks_first(self):
        self.add()
        self.run_jobs()
        for form in ({}, {"sure": "no"}, {"sure": ""}):
            self.assertEqual(self.do("remove", **form).status, 200)
            self.assertIn("This cannot be undone", self.text)
        self.assertEqual(self.pages_of("chosen"), 3)
        self.assertEqual(self.do("remove", sure="yes").status, 303)
        self.assertIn("There are none yet.", self.listing())
        self.assertEqual((self.pages_of("chosen"), self.queue.latest()), (0, []))
        self.assertNotIn(b"synthetic river", (
            self.folder / ".local/share/goreecloud/search/chosen.sqlite3").read_bytes())

    def pages_of(self, name):
        with self.library.open(name) as collection:
            return len(collection)

    def test_results_do_not_outlive_what_was_removed(self):
        self.add()
        self.run_jobs()
        found = self.page.reply(Request("POST", "/", {
            "host": "search.example.com", "x-goreecloud-account": ANN, "sec-fetch-site": "same-origin",
            "content-type": "application/x-www-form-urlencoded"}, lambda: b"q=river"))
        address = found.headers["Location"]
        self.assertEqual(self.ask("GET", address).status, 200)
        self.do("remove", sure="yes")
        self.assertEqual(self.ask("GET", address).status, 404)

    def test_removed_words_leave_the_index(self):
        self.world.pages[f"{SITE}/a"] = article("xylophones")
        self.add()
        self.run_jobs()
        file = self.folder / ".local/share/goreecloud/search/chosen.sqlite3"
        self.assertIn(b"xylophon", file.read_bytes())
        self.do("remove", sure="yes")
        self.assertNotIn(b"xylophon", file.read_bytes())

    def test_only_crawls_that_ended_are_forgotten(self):
        self.add()
        self.queue.forget(self.queue.latest())
        self.assertEqual(len(self.queue.latest()), 1)

    def test_pages_of_other_websites_stay(self):
        self.world.pages[f"{SITE}/docs/"] = article("docs")
        self.world.pages["https://example.com/"] = article("home", "/a", "/b", "/docs/")
        with self.library.open("chosen", create=True) as collection:
            collection.add(Harvest((record(1, "Elsewhere."),), (), LATE))
            elsewhere = collection.get(1).url
        self.add("example.com/docs/")
        self.add("example.com/a")
        self.run_jobs()
        self.do("remove", 1, sure="yes")
        with self.library.open("chosen") as collection:
            left = [page.url for page in collection._saved()]
        self.assertNotIn(f"{SITE}/docs/", left)
        self.assertIn(f"{SITE}/a", left)
        if not elsewhere.startswith(f"{SITE}/docs"):
            self.assertIn(elsewhere, left)

    def test_overlapping_websites(self):
        self.world.pages["https://example.com/"] = article("home", "/a", "/docs/")
        self.world.pages[f"{SITE}/docs/"] = article("docs")
        self.add()
        self.add("www.example.com/docs/")
        self.run_jobs()
        self.do("remove", 1, sure="yes")
        self.assertIn("example.com/docs 1 page saved", self.listing())
        self.assertEqual(self.pages_of("chosen"), 1)

    def test_not_while_it_is_being_read(self):
        self.add()
        self.assertEqual(self.do("remove", sure="yes").status, 409)
        self.assertIn("Stop that first", self.text)
        self.assertIn("Waiting", self.listing())
        self.assertEqual([button.get("aria-label") for button in self.outline.all("button")],
                         [None, "Stop: example.com/"])

    def test_a_missing_one(self):
        for action in ("read", "stop", "remove"):
            for number in ("1", "0", "x", "", "9" * 30):
                self.assertEqual(self.do(action, number).status, 404, (action, number))
        self.assertEqual(self.ask("GET", "/websites/1").status, 404)


class PermissionTests(WebsiteCase):
    def test_reading_does_not_include_choosing(self):
        self.add()
        self.run_jobs()
        for method, target in (("GET", "/websites"), ("GET", "/websites/1"),
                               ("POST", "/websites/add"), ("POST", "/websites/remove")):
            reply = self.ask(method, target, account=BEN, id=1, sure="yes")
            self.assertIn(reply.status, (404, 405))
        self.ask("GET", "/", account=BEN)
        self.assertNotIn("My websites", self.text)
        self.ask("POST", "/", account=BEN, q="river")
        self.assertIn("My page in chosen", self.text)

    def test_each_person_has_their_own(self):
        self.people.add("cat", CAT, [], web=False, websites="cats")
        self.add()
        self.run_jobs()
        self.ask("GET", "/websites", account=CAT)
        self.assertIn("There are none yet.", self.text)
        self.assertEqual(self.ask("POST", "/websites/remove", account=CAT, id=1,
                                  sure="yes").status, 404)
        self.ask("POST", "/", account=CAT, q="river")
        self.assertIn("Nothing found", self.text)
        self.assertEqual(self.ask("GET", "/pages/chosen/1", account=CAT).status, 404)

    def test_requests_from_other_websites_change_nothing(self):
        self.add()
        self.run_jobs()
        before = self.listing()
        for action, form in (("add", {"address": "example.org"}), ("read", {"id": 1}),
                             ("stop", {"id": 1}), ("remove", {"id": 1, "sure": "yes"})):
            for headers in ({"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"},
                            {"sec-fetch-site": "none"}):
                reply = self.ask("POST", f"/websites/{action}", headers=headers, **form)
                self.assertEqual(reply.status, 403)
            reply = self.ask("POST", f"/websites/{action}", headers={"content-type": "text/plain"},
                             **form)
            self.assertEqual(reply.status, 415)
            self.assertIn(self.ask("GET", f"/websites/{action}").status, (404, 405))
            self.assertIn(self.ask("GET", f"/websites/{action}?{urlencode(form)}").status,
                          (404, 405))
        self.assertEqual(self.listing(), before)

    def test_forms_are_strict(self):
        self.add()
        for action, form in (("add", {}), ("add", {"address": "a.com", "id": 1}), ("read", {}),
                             ("read", {"id": 1, "sure": "yes"}), ("remove", {"sure": "yes"}),
                             ("stop", {"id": 1, "x": 1})):
            self.assertEqual(self.ask("POST", f"/websites/{action}", **form).status, 400)
        self.assertEqual(len(self.queue.latest()), 1)

    def test_unusable_addresses(self):
        for address in ("", "words", "https://10.0.0.1/", "https://example.com:8443/"):
            reply = self.ask("POST", "/websites/add", address=address)
            self.assertEqual(reply.status, 400)
            field = self.outline.all("input")[0]
            self.assertEqual((field["value"], field["aria-invalid"]), (address, "true"))
            described = field["aria-describedby"].split()
            ids = [a["id"] for _, a in self.outline.tags if "id" in a]
            self.assertTrue(set(described) <= set(ids))
        self.assertFalse(self.library.exists("chosen"))

    def test_while_reading_is_off(self):
        self.add()
        self.run_jobs()
        self.is_on = False
        self.assertIn("turned off on this server", self.listing())
        self.assertEqual(self.outline.all("input")[0]["type"], "hidden")
        self.assertEqual(self.ask("POST", "/websites/add", address="example.org").status, 503)
        self.assertEqual(self.do("read").status, 503)
        self.assertEqual(self.do("remove", sure="yes").status, 303)

    def test_limits(self):
        with self.library.open("chosen", create=True) as collection:
            for number in range(MAX_WEBSITES):
                collection.add_website(choose(f"a{number}.example.org"))
        self.assertEqual(self.ask("POST", "/websites/add", address="example.com").status, 409)
        self.assertIn("Remove one first", self.text)
        for number in range(1, queues.MAX_OPEN + 1):
            self.assertEqual(self.do("read", number).status, 303)
        self.assertEqual(self.do("read", queues.MAX_OPEN + 1).status, 429)
        with self.library.open("chosen") as collection:
            self.assertEqual(len(collection.websites()), MAX_WEBSITES)

    def test_a_queue_that_cannot_be_read(self):
        with patch("crawls.queue.sqlite3.connect", side_effect=sqlite3.OperationalError):
            reply = self.ask("POST", "/websites/add", address="example.com")
        self.assertEqual(reply.status, 503)


class CommandTests(WebsiteCase):
    def person(self, *arguments):
        status = self.run_search("site", "person", *arguments)
        self.assertEqual(status, 0, self.errors)

    def test_choosing_who_may(self):
        self.person("add", "cat", "--account", CAT, "--websites", "cats")
        self.run_search("site")
        self.assertIn("cat  may read nothing saved and keep websites in cats", self.shown)
        self.assertEqual(self.people.recognize(CAT).readable, ("cats",))
        self.assertEqual(self.run_search("site", "person", "add", "dan", "--account", "d" * 64,
                                         "--websites", "../x"), 2)
        self.assertEqual(len(self.people.everyone()), 3)  # The list is still usable.

    def test_the_page_knows_whether_reading_is_on(self):
        with patch("cli.site.Server") as made:
            self.assertEqual(self.run_search("site", "run", "--socket", self.folder / "s",
                                             "--address", "https://search.example.com/"), 0)
        self.page = made.call_args.args[0]
        self.assertIn("turned off on this server", self.listing())
        command = self.folder / ".local/bin/gc-search"
        command.parent.mkdir(parents=True)
        command.touch(0o700)
        self.run_search("jobs", "on")
        self.assertNotIn("turned off", self.listing())
        self.add()
        self.assertEqual(self.queue.latest()[0].owner, owner("chosen"))

    def test_crawls_end_with_the_last_person(self):
        self.person("add", "cat", "--account", CAT, "--websites", "chosen")
        self.add()
        self.person("remove", "ann")
        self.assertEqual(self.queue.latest()[0].state, "waiting")
        self.person("add", "cat", "--account", CAT)
        self.assertEqual(self.queue.latest()[0].state, "cancelled")

    def test_lists_of_earlier_versions(self):
        path = self.folder / ".config/goreecloud/search/people.json"
        content = json.loads(path.read_text())
        for entry in content["people"].values():
            del entry["websites"]
        path.write_text(json.dumps(content))
        self.assertIsNone(self.people.recognize(ANN).websites)
        content["people"]["ann"]["websites"] = "../x"
        path.write_text(json.dumps(content))
        self.assertEqual(self.ask("GET", "/").status, 503)

    def test_no_key_can_have_the_name_of_the_page(self):
        self.assertIsNone(re.fullmatch(r"[a-z0-9-]+", owner("chosen")))


class AccessibilityTests(WebsiteCase):
    def test_every_page(self):
        self.add()
        self.run_jobs()
        self.add("example.org")
        for method, target, form in (("GET", "/websites", {}), ("GET", "/websites/1", {}),
                                     ("POST", "/websites/remove", {"id": 1}),
                                     ("POST", "/websites/add", {"address": "x"})):
            self.ask(method, target, **form)
            with self.subTest(target=target):
                self.assertEqual(len(self.outline.all("h1")), 1)
                ids = [a["id"] for _, a in self.outline.tags if "id" in a]
                self.assertEqual(len(ids), len(set(ids)))
                labels = {a.get("for") for a in self.outline.all("label")}
                for field in self.outline.all("input"):
                    self.assertTrue(field["type"] == "hidden" or field["id"] in labels)
                names = [b.get("aria-label") for b in self.outline.all("button")
                         if b.get("aria-label")]
                self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
