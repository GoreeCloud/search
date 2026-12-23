"""Crawls that programs ask for: the API, the queue and the crawler behind it."""
import json
import os
import shutil
import signal
import subprocess
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from api.keys import KeyFile
from api.operations import Api
from cli.background import only_one
from crawls import queue as queues
from crawls.queue import MAX_OPEN, Order, Queue
from library.store import Library
from serving.http import Request
from test_api import SPEC, answer_schema, mismatch
from test_crawl_command import START
from test_crawl_job import SITE, World
from test_schedule import ScheduleCase
from transports.live import NotReady


class JobCase(ScheduleCase):
    def setUp(self):
        super().setUp()
        change = patch("cli.jobs.PATIENCE", 0)
        change.start()
        self.addCleanup(change.stop)
        self.keys = KeyFile(self.folder / ".config/goreecloud/search/api-keys.json")
        self.key = self.keys.add("app", [], crawl=["family", "new"])
        self.other = self.keys.add("reader", ["family"], crawl=["other"])
        self.is_on = True
        self.queue = Queue(self.state)
        self.api = self.make_api()

    def make_api(self):
        return Api(Library(self.folder / ".local/share/goreecloud/search"), self.keys,
                   frozenset({"127.0.0.1:1"}), crawls=Queue(self.state),
                   crawls_are_on=lambda: self.is_on, clock=lambda: 0.0)

    def ask(self, method, target, body=None, *, key=None):
        answer = self.api.answer(Request(method, target, {
            "host": "127.0.0.1:1", "authorization": f"Bearer {key or self.key}",
            "content-type": "application/json"}, lambda: json.dumps(body).encode()))
        self.assertIsNone(mismatch(answer.body, answer_schema(method, target, answer.status)))
        return answer

    def start(self, collection="family", *, status=202, key=None, **fields):
        answer = self.ask("POST", "/v1/crawls", {"collection": collection, "start": [START],
                                                 **fields}, key=key)
        self.assertEqual(answer.status, status, answer.body)
        return answer.body

    def follow(self, crawl, **options):
        return self.ask("GET", f"/v1/crawls/{crawl['id']}", **options).body

    def run_jobs(self, **options):
        self.assertEqual(self.run_search("jobs", "run", **options), 0, self.errors)


class ApiTests(JobCase):
    def test_from_the_request_to_the_pages(self):
        crawl = self.start()
        self.assertEqual((crawl["state"], crawl["started_at"], crawl["pages"]),
                         ("waiting", None, 0))
        self.assertEqual((self.built, self.world.requests), ([], []))
        self.run_jobs()
        done = self.follow(crawl)
        self.assertEqual((done["state"], done["reason"], done["pages"], done["outcomes"]),
                         ("finished", "complete", 3, [{"reason": "extracted", "count": 3}]))
        self.assertTrue(done["created_at"] <= done["started_at"] <= done["ended_at"])
        self.assertEqual(self.pages(), 3)
        self.assertEqual(self.ask("GET", "/v1/crawls").body, {"crawls": [done]})
        self.run_jobs()
        self.assertEqual(self.world.requests, [])

    def test_a_second_crawl_that_finds_nothing_new_is_no_failure(self):
        self.start()
        again = self.start()
        self.run_jobs()
        self.assertEqual((self.follow(again)["state"], self.pages()), ("finished", 3))

    def test_choices_reach_the_crawler(self):
        self.world.pages[f"{SITE}/a/b"] = self.world.pages.pop(f"{SITE}/a")
        crawl = self.start("new", start=[f"{SITE}/a/b"], path_prefix="/a/", max_pages=7,
                           include_subdomains=True, max_depth=0, max_seconds=99)
        self.run_jobs()
        scope, _, _, limits = self.built[0]
        self.assertEqual((scope.hosts, scope.path_prefix, scope.include_subdomains,
                          scope.allow_http), ({"example.com"}, "/a/", True, False))
        self.assertEqual((limits.max_pages, limits.max_depth, limits.max_seconds), (7, 0, 99))
        self.assertEqual(self.follow(crawl)["pages"], 1)

    def test_a_limit_is_named_as_the_reason(self):
        crawl = self.start(max_pages=1)
        self.run_jobs()
        self.assertEqual((self.follow(crawl)["state"], self.follow(crawl)["reason"]),
                         ("finished", "page_budget"))

    def test_reading_and_crawling_are_separate_permissions(self):
        self.start()
        self.run_jobs()
        for name in ("family", "new"):
            answer = self.ask("POST", f"/v1/collections/{name}/search", {"query": "river"})
            self.assertEqual(answer.status, 404)
        self.assertEqual(self.ask("GET", "/v1/collections").body, {"collections": []})
        reader = self.keys.add("only-reads", ["family"])
        answers = [self.start(name, status=403, key=reader) for name in ("family", "absent")]
        answers.append(self.start("family", status=403, key=self.other))
        self.assertEqual({answer["error"]["code"] for answer in answers},
                         {"crawl_not_permitted"})
        self.assertEqual(answers[0], answers[1])
        self.assertEqual(len(self.queue.latest()), 1)

    def test_other_keys_see_and_change_nothing(self):
        crawl = self.start()
        for method, path in (("GET", ""), ("POST", "/cancel")):
            for identifier in (crawl["id"], "0" * 32):
                answer = self.ask(method, f"/v1/crawls/{identifier}{path}", key=self.other)
                self.assertEqual((answer.status, answer.body["error"]["code"]),
                                 (404, "not_found"))
        self.assertEqual(self.ask("GET", "/v1/crawls", key=self.other).body, {"crawls": []})
        self.assertEqual(self.follow(crawl)["state"], "waiting")

    def test_unusable_requests(self):
        for fields in ({"start": []}, {"start": START}, {"start": [1]}, {"start": [START] * 21},
                       {"start": ["http://example.com/"]}, {"start": ["https://10.0.0.1/"]},
                       {"start": ["https://localhost/"]}, {"start": ["--resume=/etc/passwd"]},
                       {"start": ["https://example.com:8443/"]}, {"start": [START, "x"]},
                       {"path_prefix": "a"}, {"path_prefix": "/a/"}, {"path_prefix": 1},
                       {"include_subdomains": 1}, {"max_pages": 0}, {"max_pages": 501},
                       {"max_pages": True}, {"max_pages": "5"}, {"max_depth": 11},
                       {"max_depth": -1}, {"max_seconds": 9}, {"max_seconds": 3601},
                       {"allow_http": True}, {"operator_networks": "/dev/null"},
                       {"collection": 1}, {"collection": None}):
            with self.subTest(fields=fields):
                code = self.start(status=400, **fields)["error"]["code"]
                self.assertEqual(code, "invalid_request")
        self.start("../family", status=403)
        self.assertEqual(self.queue.latest(), [])
        self.assertFalse(self.queue.marker.exists())

    def test_the_contract_has_the_same_limits(self):
        fields = SPEC["components"]["schemas"]["CrawlRequest"]["properties"]
        standard = Order("family", (START,))
        for name, (low, high) in queues.RANGES.items():
            self.assertEqual((fields[name]["minimum"], fields[name]["maximum"],
                              fields[name]["default"]), (low, high, getattr(standard, name)))
        self.assertEqual(fields["start"]["maxItems"], queues.MAX_START)

    def test_every_program_has_its_share(self):
        crawls = [self.start() for _ in range(MAX_OPEN)]
        answer = self.ask("POST", "/v1/crawls", {"collection": "family", "start": [START]})
        self.assertEqual((answer.status, answer.body["error"]["code"]), (429, "too_many_crawls"))
        self.assertIn("Retry-After", answer.headers)
        self.start("other", key=self.other)
        self.ask("POST", f"/v1/crawls/{crawls[0]['id']}/cancel")
        self.start()

    def test_nothing_is_taken_while_it_is_off(self):
        crawl = self.start()
        self.is_on = False
        self.assertEqual(self.start(status=503)["error"]["code"], "crawls_off")
        self.assertEqual(self.follow(crawl)["state"], "waiting")
        self.assertEqual(self.ask("POST", f"/v1/crawls/{crawl['id']}/cancel").body["state"],
                         "cancelled")

    def test_the_reason_for_not_starting_is_for_the_owner_only(self):
        crawl = self.start()
        self.run_jobs(build=NotReady("the operator file /home/me/private\x1b[31m is missing"))
        shown = self.follow(crawl)
        self.assertEqual((shown["state"], shown["reason"]), ("failed", "not_started"))
        self.assertNotIn("private", json.dumps(shown))
        self.run_search("jobs")
        self.assertIn("/home/me/private", self.shown)
        self.assertNotIn("\x1b", self.shown)

    def test_no_page_is_a_failure(self):
        self.world.pages.clear()
        crawl = self.start()
        self.run_jobs()
        shown = self.follow(crawl)
        self.assertEqual((shown["state"], shown["pages"]), ("failed", 0))
        self.assertTrue(shown["outcomes"])


class EndingTests(JobCase):
    def test_cancelling_a_waiting_crawl(self):
        crawl = self.start()
        for _ in range(2):
            shown = self.ask("POST", f"/v1/crawls/{crawl['id']}/cancel").body
            self.assertEqual((shown["state"], shown["reason"]), ("cancelled", "cancelled"))
        self.run_jobs()
        self.assertEqual(self.world.requests, [])

    def test_cancelling_a_running_crawl_keeps_what_was_read(self):
        crawl, following = self.start(), self.start("new")
        address = f"/v1/crawls/{crawl['id']}/cancel"

        def cancel():
            shown = self.ask("POST", address).body
            self.assertEqual((shown["state"], shown["cancel_requested"]), ("running", True))
        fetch = World.get

        def get(world, destination, url, *arguments):
            if url.url == f"{SITE}/a" and self.follow(crawl)["state"] == "running":
                cancel()
            return fetch(world, destination, url, *arguments)
        with patch.object(World, "get", get):
            self.run_jobs()
        self.assertEqual((self.follow(crawl)["state"], self.follow(crawl)["pages"],
                          self.pages()), ("cancelled", 2, 2))
        self.assertEqual(self.follow(following)["state"], "finished")
        self.assertEqual(self.ask("POST", address).body["state"], "cancelled")

    def interrupt_at(self, address):
        fetch = World.get

        def get(world, destination, url, *arguments):
            if url.url == address:
                os.kill(os.getpid(), signal.SIGTERM)
            return fetch(world, destination, url, *arguments)
        with patch.object(World, "get", get):
            self.run_jobs()

    def test_a_restart_in_good_order_goes_on_where_it_was(self):
        crawl, following = self.start(max_pages=2), self.start("new")
        self.interrupt_at(START)
        shown = self.follow(crawl)
        self.assertEqual((shown["state"], shown["reason"], shown["pages"]), ("waiting", None, 1))
        self.assertEqual(self.follow(following)["started_at"], None)
        self.assertTrue(self.queue.marker.exists())
        saved = "".join(path.read_text() for path in self.state.glob("crawl-*.json"))
        self.assertIn(START, saved)
        self.assertNotIn("synthetic", saved)
        self.api = self.make_api()
        self.queue.cancel(following["id"])
        self.run_jobs()
        shown = self.follow(crawl)
        self.assertEqual((shown["state"], shown["pages"], self.pages()), ("finished", 2, 2))
        self.assertNotIn(START, [url for _, url, *_ in self.world.requests])
        self.assertEqual(list(self.state.glob("crawl-*.json")), [])

    def test_an_interrupted_crawl_never_exceeds_its_limit(self):
        crawl = self.start(max_pages=1)
        self.interrupt_at(START)
        self.run_jobs()
        self.assertEqual((self.follow(crawl)["state"], self.follow(crawl)["reason"],
                          self.pages()), ("finished", "page_budget", 1))

    def test_orderly_restarts_do_not_count_as_failures(self):
        crawl = self.start()
        for _ in range(queues.MAX_ATTEMPTS + 1):
            self.queue.release(self.queue.claim())
        for _ in range(2):  # The second time, as if the first had crashed.
            self.assertEqual(self.queue.claim().id, crawl["id"])

    def test_a_killed_crawler_is_tried_again_but_not_for_ever(self):
        crawl = self.start()
        self.queue.note(self.queue.claim(), {"extracted": 2})
        self.run_jobs()
        shown = self.follow(crawl)
        self.assertEqual((shown["state"], shown["pages"], self.pages()), ("finished", 3, 3))
        crawl = self.start()
        for _ in range(queues.MAX_ATTEMPTS):
            self.assertEqual(self.queue.claim().id, crawl["id"])
        self.run_jobs()
        self.assertEqual((self.follow(crawl)["state"], self.follow(crawl)["reason"]),
                         ("failed", "interrupted"))
        self.assertEqual(self.world.requests, [])

    def test_a_crawl_cancelled_while_the_crawler_was_dead(self):
        crawl = self.start()
        self.queue.claim()
        self.queue.cancel(crawl["id"])
        self.assertIsNone(self.queue.claim())
        self.assertEqual(self.follow(crawl)["state"], "cancelled")

    def test_removing_the_key_ends_its_crawls(self):
        crawl, other = self.start(), self.start("other", key=self.other)
        self.assertEqual(self.run_search("api", "key", "remove", "app"), 0, self.errors)
        self.assertEqual([self.queue.find(item["id"]).state for item in (crawl, other)],
                         ["cancelled", "waiting"])


class QueueTests(JobCase):
    def test_the_files_are_private(self):
        self.addCleanup(os.umask, os.umask(0))
        self.start()
        self.assertEqual({path.name: path.stat().st_mode & 0o777 for path in
                          self.state.iterdir()},
                         {"crawls.sqlite3": 0o600, "crawls.waiting": 0o600})

    def test_a_request_during_the_last_check_is_not_lost(self):
        remove = Path.unlink

        def late(path, **options):
            remove(path, **options)
            if path == self.queue.marker and not self.queue.latest():
                self.queue.add("app", Order("family", (START,)))
                remove(path, **options)
        with patch.object(Path, "unlink", late):
            self.assertFalse(self.queue.is_empty())
        self.assertTrue(self.queue.marker.exists())
        self.run_jobs()
        self.assertFalse(self.queue.marker.exists())
        self.assertEqual(self.queue.latest()[0].state, "finished")

    def test_scheduled_updates_come_first(self):
        self.start()
        lock = only_one(self.state)
        lock.__enter__()
        waited = []

        def sleep(seconds):
            self.assertEqual(self.world.requests, [])
            waited.append(seconds)
            if len(waited) == 3:
                lock.__exit__(None, None, None)
        with patch("cli.jobs.time.sleep", sleep):
            self.run_jobs()
        self.assertEqual((len(waited), self.pages()), (3, 3))

    def test_a_request_to_stop_ends_the_waiting(self):
        self.start()
        with only_one(self.state), patch(
                "cli.jobs.time.sleep", lambda seconds: os.kill(os.getpid(), signal.SIGTERM)):
            self.run_jobs()
        self.assertEqual(self.queue.latest()[0].state, "waiting")
        self.assertTrue(self.queue.marker.exists())

    def test_old_crawls_are_forgotten(self):
        old, waiting = self.start(), self.start()
        self.queue.cancel(old["id"])
        later = queues._now() + queues.KEPT + timedelta(days=1)
        with patch("crawls.queue._now", lambda: later):
            self.start()
        self.assertIsNone(self.queue.find(old["id"]))
        self.assertIsNotNone(self.queue.find(waiting["id"]))

    def test_another_format_is_left_alone(self):
        self.start()
        with patch("crawls.queue.FORMAT_VERSION", 2):
            self.assertEqual(self.ask("GET", "/v1/crawls").status, 503)
            self.assertEqual(self.run_search("jobs"), 2)
        self.assertIn("another format", self.errors)
        self.assertEqual(len(self.queue.latest()), 1)


class CommandTests(JobCase):
    def install(self):
        command = self.folder / ".local/bin/gc-search"
        command.parent.mkdir(parents=True)
        command.touch(0o700)

    def test_on_and_off(self):
        self.install()
        unit = "goreecloud-search-jobs"
        mark = self.state / "crawls.on"
        self.assertFalse(mark.exists())
        self.assertEqual(self.run_search("jobs", "on"), 0)
        self.assertTrue(mark.exists())
        self.addCleanup(lambda: self.assertFalse(mark.exists()))
        self.assertEqual(self.calls, [("daemon-reload",), ("enable", f"{unit}.path"),
                                      ("restart", f"{unit}.path")])
        self.run_search("jobs")
        self.assertIn("Crawls for programs are on.", self.shown)
        self.calls.clear()
        self.assertEqual(self.run_search("jobs", "off"), 0)
        self.assertEqual(self.calls, [("disable", "--now", f"{unit}.path"),
                                      ("stop", f"{unit}.service", f"{unit}.path"),
                                      ("daemon-reload",)])

    def test_the_service_takes_crawls_only_while_they_are_on(self):
        self.install()
        with patch("cli.api.Server") as made:
            self.assertEqual(self.run_search("api", "run"), 0, self.errors)
        api = made.call_args.args[0]

        def ask():
            return api.answer(Request("POST", "/v1/crawls", {
                "host": "127.0.0.1:17480", "authorization": f"Bearer {self.key}",
                "content-type": "application/json"}, lambda: json.dumps(
                    {"collection": "family", "start": [START]}).encode())).status
        self.assertEqual(ask(), 503)
        self.run_search("jobs", "on")
        self.assertEqual(ask(), 202)
        self.run_search("jobs", "off")
        self.assertEqual(ask(), 503)
        self.assertEqual(len(self.queue.latest()), 1)

    def test_listing_and_cancelling(self):
        crawl = self.start()
        self.run_search("jobs")
        self.assertIn(f"{crawl['id']}  waiting  0 pages into family for app", self.shown)
        self.assertEqual(self.run_search("jobs", "cancel", crawl["id"]), 0)
        self.assertEqual(self.follow(crawl)["state"], "cancelled")
        self.assertEqual(self.run_search("jobs", "cancel", "x"), 2)

    def test_keys(self):
        self.assertEqual(self.run_search("api", "key", "add", "none"), 2)
        self.assertEqual(self.run_search("api", "key", "add", "bad", "--crawl", "../x"), 2)
        self.assertEqual(self.run_search("api", "key", "add", "bad", "--read", "absent"), 2)
        self.assertEqual(self.run_search("api", "key", "add", "both", "--read", "fresh",
                                         "--crawl", "fresh"), 0, self.errors)
        self.run_search("api")
        self.assertIn("both  may read fresh and crawl into fresh  added", self.shown)
        self.assertIn("app  may crawl into family, new  added", self.shown)

    @unittest.skipUnless(shutil.which("systemd-analyze"), "needs systemd")
    def test_systemd_accepts_the_units(self):
        self.install()
        self.run_search("jobs", "on")
        units = sorted((self.folder / ".config/systemd/user").iterdir())
        self.assertEqual(len(units), 2)
        done = subprocess.run(
            ["systemd-analyze", "--user", "verify", *map(str, units)], check=False,
            capture_output=True, text=True, env={"HOME": str(self.folder), "PATH": "/usr/bin:/bin",
                                                 "XDG_RUNTIME_DIR": str(self.folder)})
        self.assertNotIn("goreecloud-search-jobs", done.stderr + done.stdout)


if __name__ == "__main__":
    unittest.main()
