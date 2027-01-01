"""Websites that are added by themselves, with invented websites and days."""
import json
import os
import re
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from fnmatch import fnmatchcase
from pathlib import Path
from unittest.mock import patch

from federation.answer import WebAnswer
from test_web_page import ANN, BEN
from test_web_search import FakeService, web
from test_websites import WebsiteCase
from webapp.application import ACCOUNT_HEADER, ADD_ON_HEADER, WebPage
from webapp.habits import MAX_NAMES, SCHEMA, Habit, Habits
from webapp.unsuitable import owner, site_name

FIRST = date(2026, 12, 1)
OWN = "search.example.net"


class NameTests(unittest.TestCase):
    def test_ordinary_websites(self):
        for host, name in (("www.example.org", "example.org"), ("Example.ORG", "example.org"),
                           ("news.example.co.uk", "news.example.co.uk"), ("essex.ac.uk",) * 2,
                           ("mailer.example.org",) * 2, ("example.id",) * 2,
                           ("docs.python.org",) * 2, ("kitchen.example.org",) * 2):
            self.assertEqual(site_name(host, OWN), name, host)

    def test_what_is_left_out(self):
        for host in ("chase.com", "secure.chase.com", "smalltownbank.example.org", "x.bank",
                     "mychart.example.org", "patients.example.org", "northhealth.example.org", "st-mary-hospital.example",
                     "mail.example.org", "webmail.example.org", "login.example.org",
                     "accounts.example.org", "my.example.org", "shop.example.org", "a.store",
                     "amazon.com", "www.amazon.co.uk", "smile.amazon.de", "pornhub.com",
                     "a.xxx", "sex.example.org", "m.youtube.com", "en.wikipedia.org", "x.com",
                     "google.com", "news.google.com", "dating.example.org",
                     "example.net", "drive.example.net", "search.example.net",
                     "localhost", "10.0.0.1", "router.lan", "nas.local", "", "a b.org",
                     "user@example.org", "example.org/path", "example.org:8443", "-", "[::1]"):
            self.assertIsNone(site_name(host, OWN), host)

    def test_the_owner(self):
        for host, name in (("a.b.example.org", "example.org"), ("example.co.uk",) * 2,
                           ("a.example.com.au", "example.com.au"), ("example.de",) * 2,
                           ("co.uk",) * 2):
            self.assertEqual(owner(host), name)

    def test_an_owner_below_a_shared_ending(self):
        self.assertEqual(site_name("example.co.uk", "search.mine.co.uk"), "example.co.uk")
        self.assertIsNone(site_name("www.mine.co.uk", "search.mine.co.uk"))


class HabitsCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state/habits.json"
        self.day = FIRST
        self.habits = Habits(self.path, lambda: self.day)

    def visit(self, name, *offsets):
        for offset in offsets:
            self.day = FIRST + timedelta(days=offset)
            self.habits.note(ANN, name)


class HabitsTests(HabitsCase):
    def test_nothing_is_kept_before_it_is_on(self):
        self.visit("a.org", 0, 1, 2)
        self.habits.add_on_reported(ANN)
        self.habits.mark_added(ANN, "a.org")
        self.assertFalse(self.path.exists())
        self.assertEqual(self.habits.of(ANN), Habit())
        self.assertFalse(self.habits.is_wanted(ANN, "a.org", often=True))
        self.assertFalse(self.habits.counts_results(ANN))

    def test_three_different_days(self):
        self.addCleanup(os.umask, os.umask(0))
        self.habits.turn(ANN, True)
        self.visit("a.org", 0, 0, 0, 5)
        self.assertFalse(self.habits.is_wanted(ANN, "a.org"))
        self.visit("a.org", 9)
        self.assertTrue(self.habits.is_wanted(ANN, "a.org"))
        self.assertFalse(self.habits.is_wanted(BEN, "a.org"))
        self.visit("a.org", 10)
        self.assertEqual(len(self.habits.of(ANN).visits["a.org"]), 3)
        self.habits.turn(ANN, False)
        self.habits.note(ANN, "a.org")
        self.assertEqual(self.habits.of(ANN).visits, {})
        self.habits.turn(ANN, True)
        self.visit("a.org", 0, 5, 9)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        self.day = FIRST + timedelta(days=30)
        self.assertFalse(self.habits.is_wanted(ANN, "a.org"))

    def test_old_days_and_many_names_are_forgotten(self):
        self.habits.turn(ANN, True)
        self.visit("old.org", 0)
        self.visit("new.org", 30)
        self.assertEqual(list(self.habits.of(ANN).visits), ["new.org"])
        for number in range(MAX_NAMES + 5):
            self.habits.note(ANN, f"n{number}.org")
        names = list(self.habits.of(ANN).visits)
        self.assertEqual((len(names), names[-1]), (MAX_NAMES, f"n{MAX_NAMES + 4}.org"))
        self.assertNotIn("new.org", names)

    def test_not_too_many_at_once_or_in_all(self):
        self.habits.turn(ANN, True)
        for number in range(3):
            self.assertTrue(self.habits.is_wanted(ANN, f"n{number}.org", often=True))
            self.habits.mark_added(ANN, f"n{number}.org")
        self.assertFalse(self.habits.is_wanted(ANN, "more.org", often=True))
        self.day += timedelta(days=1)
        self.assertTrue(self.habits.is_wanted(ANN, "more.org", often=True))
        for number in range(3, 30):
            self.habits.mark_added(ANN, f"n{number}.org")
        self.day += timedelta(days=1)
        self.assertFalse(self.habits.is_wanted(ANN, "more.org", often=True))

    def test_decisions_last(self):
        self.habits.turn(ANN, True)
        self.visit("a.org", 0, 1)
        self.habits.mark_added(ANN, "a.org")
        self.habits.mark_unwanted(ANN, "a.org")
        self.assertEqual(self.habits.of(ANN).visits, {})
        for _ in range(2):  # Added by hand and removed, twice.
            self.habits.mark_unwanted(ANN, "by-hand.org")
        self.assertEqual(self.habits.of(ANN).never, ["a.org", "by-hand.org"])
        self.visit("a.org", 0, 1, 2)
        self.assertEqual(self.habits.of(ANN).visits, {})
        self.habits.clear(ANN)
        self.habits.turn(ANN, False)
        self.habits.turn(ANN, True)
        self.assertFalse(self.habits.is_wanted(ANN, "a.org", often=True))
        self.habits.allow_again(ANN, "a.org")
        self.habits.allow_again(ANN, "unknown.org")
        self.assertTrue(self.habits.is_wanted(ANN, "a.org", often=True))
        self.habits.mark_refused(ANN, "a.org")
        self.day += timedelta(days=89)
        self.assertFalse(self.habits.is_wanted(ANN, "a.org", often=True))
        self.day += timedelta(days=1)
        self.assertTrue(self.habits.is_wanted(ANN, "a.org", often=True))

    def test_turning_off_and_forgetting(self):
        for account in (ANN, BEN):
            self.habits.turn(account, True)
            self.habits.note(account, "a.org")
        self.habits.add_on_reported(ANN)
        self.habits.mark_added(ANN, "kept.org")
        self.habits.turn(ANN, False)
        self.assertEqual(self.habits.of(ANN), Habit(added={"kept.org": "2026-12-01"}))
        self.habits.forget(ANN)
        self.assertNotIn(ANN, self.path.read_text())
        self.assertEqual(list(self.habits.of(BEN).visits), ["a.org"])

    def test_the_add_on_counts_instead(self):
        self.habits.turn(ANN, True)
        self.assertTrue(self.habits.counts_results(ANN))
        self.habits.add_on_reported(ANN)
        self.assertFalse(self.habits.counts_results(ANN))
        self.day += timedelta(days=14)
        self.assertTrue(self.habits.counts_results(ANN))

    def test_a_damaged_file_turns_nothing_on(self):
        self.path.parent.mkdir()
        good = {"on": True, "visits": {}, "added": {}, "refused": {}, "never": [], "add_on": None}
        for text in ("", "[]", "null", json.dumps({"schema": "x", "accounts": {ANN: good}}),
                     *(json.dumps({"schema": SCHEMA, "accounts": accounts}) for accounts in (
                         [], {ANN: []}, {ANN: {"on": True}}, {ANN: {**good, "on": 1}},
                         {ANN: {**good, "visits": {"a.org": ["soon"]}}},
                         {ANN: {**good, "added": {"a.org": 1}}}, {ANN: {**good, "never": "x"}},
                         {ANN: {**good, "never": [1]}}))):
            with self.subTest(text=text):
                self.path.write_text(text)
                self.assertFalse(self.habits.of(ANN).on)
                self.visit("a.org", 0)
                self.assertEqual(self.path.read_text(), text)
        self.habits.turn(ANN, True)
        self.assertTrue(self.habits.of(ANN).on)
        self.path.write_text("{")
        self.habits.forget(ANN)
        self.assertFalse(self.path.exists())


class PageCase(WebsiteCase):
    def setUp(self):
        super().setUp()
        self.day = datetime.now(UTC).date()
        self.habits = Habits(self.folder / "habits.json", lambda: self.day)
        self.service = FakeService(WebAnswer(tuple(web("https://www.example.com/deep/page?x=1",
                                                       "https://chase.com/", "https://other.org/"))))
        self.people.add("ann", ANN, [], web=True, websites="chosen")
        self.page = WebPage(self.library, self.people, "https://search.example.net/",
                            web=self.service, crawls=self.queue,
                            crawls_are_on=lambda: self.is_on, habits=self.habits,
                            clock=lambda: 0.0)

    def ask(self, method, target, *, headers=None, **options):
        return super().ask(method, target,
                           headers={"host": "search.example.net", **(headers or {})}, **options)

    def set(self, action, **form):
        reply = self.ask("POST", f"/automatic/{action}", **form)
        self.assertEqual((reply.status, reply.headers["Location"]), (303, "/automatic"))

    def results(self):
        self.ask("POST", "/", q="river")
        return [a["href"] for a in self.outline.all("a") if a.get("rel")]

    def report(self, names, **options):
        headers = {"x-search-add-on": "add-on", "sec-fetch-site": "cross-site"}
        return self.ask("POST", "/automatic/visited", names=names,
                        headers={**headers, **options.pop("headers", {})}, **options).status

    def names(self):
        if not self.library.exists("chosen"):
            return []
        with self.library.open("chosen") as collection:
            return [website.choice.name for website in collection.websites()]


class OpeningTests(PageCase):
    def test_off_means_plain_links(self):
        self.assertIn("https://www.example.com/deep/page?x=1", self.results())
        self.ask("GET", "/websites")
        self.assertIn("/automatic", [a["href"] for a in self.outline.all("a")])
        self.ask("GET", "/automatic")
        self.assertIn("This is off, and nothing is remembered.", self.text)
        self.assertEqual(self.report("example.com"), 409)
        self.assertFalse((self.folder / "habits.json").exists())

    def test_from_results_to_a_saved_website(self):
        self.set("on")
        for _ in range(3):
            self.assertEqual(self.names(), [])
            first = self.results()[0]
            self.assertRegex(first, r"^/open/[A-Za-z0-9_-]{22}/1$")
            reply = self.ask("GET", first)
            self.assertEqual((reply.status, reply.headers["Location"], reply.content),
                             (303, "https://www.example.com/deep/page?x=1", b""))
            self.assertEqual(reply.headers["Referrer-Policy"], "same-origin")
            self.day += timedelta(days=1)
        self.assertEqual(self.names(), ["example.com/"])
        self.assertNotIn("deep", (self.folder / "habits.json").read_text())
        self.assertNotIn("river", (self.folder / "habits.json").read_text())
        self.run_jobs()
        self.assertIn("added by itself", self.listing())
        self.ask("GET", "/automatic")
        self.assertIn("example.com, added", self.text)
        self.assertNotIn("3 of 3 days", self.text)

    def test_banks_are_opened_but_not_remembered(self):
        self.set("on")
        self.assertEqual(self.ask("GET", self.results()[1]).headers["Location"],
                         "https://chase.com/")
        self.assertEqual(self.habits.of(ANN).visits, {})
        self.ask("GET", self.results()[2])
        self.ask("GET", "/automatic")
        self.assertIn("other.org, 1 of 3 days", self.text)

    def test_links_belong_to_one_person_and_one_list(self):
        self.set("on")
        first = self.results()[0]
        self.people.add("ben", BEN, [], web=True, websites="others")
        self.assertEqual(self.ask("GET", first, account=BEN).status, 404)
        for target in (first[:-1] + "9", first[:-1] + "0", first + "?x=1", "/open/x/1",
                       "/open/" + "a" * 22 + "/1"):
            self.assertEqual(self.ask("GET", target).status, 404, target)
        self.assertEqual(self.habits.of(ANN).visits, {})

    def test_nothing_that_goes_wrong_keeps_people_from_a_website(self):
        self.set("on")
        for _ in range(2):
            self.ask("GET", self.results()[0])
            self.day += timedelta(days=1)
        first = self.results()[0]
        for target, error in (("library.store.Library.open", OSError(5, "broken")),
                              ("webapp.habits.os.replace", OSError(28, "full"))):
            with self.subTest(target=target), patch(target, side_effect=error):
                self.assertEqual(self.ask("GET", first).status, 303)
        self.is_on = False
        self.assertEqual(self.ask("GET", first).status, 303)
        self.assertEqual(self.names(), [])
        self.is_on = True
        self.ask("GET", first)
        self.assertEqual(self.names(), ["example.com/"])

    def test_people_without_websites_of_their_own(self):
        self.people.add("ben", BEN, ["chosen"], web=True)
        for method, target in (("GET", "/automatic"), ("POST", "/automatic/on")):
            self.assertIn(self.ask(method, target, account=BEN).status, (404, 405))
        self.assertFalse(self.habits.of(BEN).on)


class HeaderTests(unittest.TestCase):
    def test_the_web_server_lets_the_header_of_the_add_on_through(self):
        """It takes headers away that could claim an account. That once took this one too."""
        rules = (Path(__file__).parents[1] / "docs/WEB-PAGE.md").read_text()
        taken = re.findall(r"^ +request_header -(\S+)$", rules, re.M)
        self.assertIn("X-GoreeCloud-*", taken)
        for pattern in taken:
            self.assertFalse(fnmatchcase(ADD_ON_HEADER, pattern.lower()), pattern)
            self.assertIn("the header `X-Search-Add-On: add-on`", rules)
        self.assertTrue(any(fnmatchcase(ACCOUNT_HEADER, pattern.lower()) for pattern in taken))


class AddOnTests(PageCase):
    def setUp(self):
        super().setUp()
        self.set("on")

    def test_names_that_are_visited_often(self):
        self.assertEqual(self.report("www.example.com chase.com mail.example.org"), 204)
        self.assertEqual(self.names(), ["example.com/"])
        self.assertIn("https://www.example.com/deep/page?x=1", self.results())
        self.ask("GET", "/automatic")
        self.assertIn("The Firefox add-on counts what you visit.", self.text)
        self.assertEqual(self.report("example.com"), 204)
        self.assertEqual(self.names(), ["example.com/"])

    def test_only_the_add_on_may_report(self):
        for headers in ({"x-search-add-on": ""}, {"x-search-add-on": "x"},
                        {"x-search-add-on": "", "sec-fetch-site": "same-origin"}):
            self.assertEqual(self.report("example.com", headers=headers), 403)
        self.assertEqual(self.report("example.com", account="c" * 64), 403)
        for action in ("on", "off", "clear", "allow"):
            reply = self.ask("POST", f"/automatic/{action}", headers={
                "x-search-add-on": "add-on", "sec-fetch-site": "cross-site"})
            self.assertEqual(reply.status, 403)
        self.assertEqual(self.ask("OPTIONS", "/automatic/visited").status, 405)
        self.assertEqual(self.names(), [])

    def test_strange_reports(self):
        self.assertEqual(self.report(" ".join(f"n{n}.org" for n in range(51))), 400)
        self.assertEqual(self.report("example.com", x="1"), 400)
        self.assertEqual(self.report("<script> \x00 ../.. http://example.com/ 10.0.0.1"), 204)
        self.assertEqual(self.report(""), 204)
        self.assertEqual(self.names(), [])

    def test_removing_is_remembered(self):
        self.report("example.com")
        self.run_jobs()
        self.do("remove")
        self.assertIn("Search will not add it by itself again.", self.text)
        self.do("remove", sure="yes")
        self.assertEqual(self.names(), [])
        self.report("example.com")
        self.assertEqual(self.names(), [])
        self.ask("GET", "/automatic")
        self.assertIn("Never added again", self.text)
        self.set("allow", name="example.com")
        self.report("example.com")
        self.assertEqual(self.names(), ["example.com/"])

    def test_a_website_that_was_chosen_by_hand_stays_so(self):
        self.add("example.com")
        self.report("example.com")
        self.run_jobs()
        self.assertNotIn("added by itself", self.listing())
        self.assertEqual(list(self.habits.of(ANN).refused), ["example.com"])
        self.do("remove")
        self.assertIn("Search will not add it by itself again.", self.text)
        self.do("remove", sure="yes")
        self.assertEqual(self.habits.of(ANN).never, ["example.com"])
        self.report("example.com")
        self.assertEqual(self.names(), [])

    def test_removing_while_it_is_off_says_nothing_about_it(self):
        self.set("off")
        self.add("example.com")
        self.do("remove")
        self.assertNotIn("will not add it", self.text)
        self.do("remove", sure="yes")
        self.assertEqual(self.habits.of(ANN).never, [])

    def test_a_website_that_is_being_read_stays(self):
        self.report("example.com")
        self.report("one.example.org")
        self.assertEqual(self.names(), ["example.com/", "one.example.org/"])

    def refresh_boundary(self):
        # The synthetic crawler has its own clock. Measure age from its saved page.
        with self.library.open("chosen", read_seconds=5) as collection:
            read_at = collection.websites()[0].read_at
        self.assertIsNotNone(read_at)
        return datetime.fromisoformat(read_at) + timedelta(days=7)

    def test_old_links_do_nothing_after_turning_it_off(self):
        self.habits.clear(ANN)
        first = self.results()[0]
        self.assertTrue(first.startswith("/open/"))
        self.report("example.com")
        self.run_jobs()
        self.set("off")
        with patch("webapp.application.datetime", wraps=datetime) as clock:
            clock.now.return_value = self.refresh_boundary() + timedelta(seconds=1)
            self.assertEqual(self.ask("GET", first).status, 303)
        self.assertEqual(len(self.queue.latest()), 1)
        self.assertEqual(self.habits.of(ANN).visits, {})

    def test_websites_that_give_nothing_disappear(self):
        self.report("silent.example.org")
        self.run_jobs()
        self.assertEqual(self.names(), ["silent.example.org/"])
        self.report("example.com")
        self.assertEqual(self.names(), ["example.com/"])
        self.report("silent.example.org")
        self.assertEqual(self.names(), ["example.com/"])

    def test_old_copies_are_read_again(self):
        self.report("example.com")
        self.run_jobs()
        boundary = self.refresh_boundary()
        with patch("webapp.application.datetime", wraps=datetime) as clock:
            for seconds, expected in [(-1, 1), (0, 1), (1, 2)]:
                with self.subTest(seconds_from_boundary=seconds):
                    clock.now.return_value = boundary + timedelta(seconds=seconds)
                    self.assertEqual(self.report("example.com"), 204)
                    self.assertEqual(len(self.queue.latest()), expected)

    def test_somebody_else_removes_it(self):
        self.report("example.com")
        self.run_jobs()
        with self.library.open("chosen") as collection:
            collection.remove_website(collection.websites()[0])
        self.report("example.com")
        self.assertEqual((self.names(), self.habits.of(ANN).added), ([], {}))
        self.report("example.com")
        self.assertEqual(self.names(), ["example.com/"])

    def test_a_full_queue_leaves_nothing_behind(self):
        with patch("crawls.queue.MAX_OPEN", 1):
            self.report("one.example.org two.example.com")
        self.assertEqual(self.names(), ["one.example.org/"])
        self.assertEqual(list(self.habits.of(ANN).added), ["one.example.org"])

    def test_forgetting_and_turning_off(self):
        self.habits.note(ANN, "other.org")
        self.set("clear")
        self.assertEqual(self.habits.of(ANN).visits, {})
        self.set("off")
        self.assertEqual(self.report("example.com"), 409)
        self.assertEqual(self.ask("POST", "/automatic/on", x="1").status, 400)
        self.assertFalse(self.habits.of(ANN).on)


if __name__ == "__main__":
    unittest.main()
