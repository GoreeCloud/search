"""Scheduled updates over an in-memory site. systemd is never called here."""
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from cli.main import main
from cli.schedule import Schedule
from crawling.job import TransportError
from library.store import Library
from test_crawl_command import START, CommandCase
from test_crawl_job import SITE, World, article

OTHER = "https://other.com/"


class ScheduleCase(CommandCase):
    def setUp(self):
        super().setUp()
        self.time = datetime(2026, 12, 22, 12, tzinfo=UTC)
        self.calls = []
        for target, stand_in in (("cli.schedule._now", lambda: self.time),
                                 ("cli.units.systemctl",
                                  lambda *words: self.calls.append(words) or "")):
            change = patch(target, new=stand_in)
            change.start()
            self.addCleanup(change.stop)
        self.config = self.folder / ".config/goreecloud/search/schedule.json"
        self.state = self.folder / ".local/state/goreecloud/search"

    def run_search(self, *arguments, build=None):
        shown, errors = io.StringIO(), io.StringIO()
        self.world = World({**self.world.pages})
        with (patch("cli.crawl.live_crawler", side_effect=build or self.build),
              contextlib.redirect_stdout(shown), contextlib.redirect_stderr(errors)):
            try:
                status = main([str(argument) for argument in arguments])
            except SystemExit as stop:
                status = stop.code
        self.shown, self.errors = shown.getvalue(), errors.getvalue()
        return status

    def add(self, *arguments):
        self.assertEqual(self.run_search("schedule", "add", "family", START, *arguments), 0,
                         self.errors)

    def later(self, **time):
        self.time += timedelta(**time)

    def pages(self):
        with Library(self.folder / ".local/share/goreecloud/search").open("family") as found:
            return len(found)

    def listing(self):
        self.run_search("schedule")
        return self.shown

    def result(self):
        return json.loads((self.state / "updates.json").read_text())["collections"]["family"]


class ChoosingTests(ScheduleCase):
    def test_nothing_is_updated_unless_it_was_chosen(self):
        self.run_command(START, "--into", "family")
        self.assertEqual(self.run_search("update"), 0)
        self.assertEqual(self.world.requests, [])
        self.assertIn("No update is due.", self.errors)
        self.assertEqual(self.run_search("update", "family"), 2)
        self.assertEqual(self.world.requests, [])

    def test_add_shows_the_scope_and_makes_no_request(self):
        self.add("--max-pages", 5, "--every", "6h")
        self.assertIn("5 pages", self.errors)
        self.assertIn("family will be updated every 6h.", self.shown)
        self.assertIn("Automatic updates are off.", self.shown)
        self.assertEqual((self.world.requests, self.built), ([], []))
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        entry = json.loads(self.config.read_text())["collections"]["family"]
        self.assertEqual((entry["every_hours"], entry["arguments"]),
                         (6, [START, "--max-pages", "5"]))

    def test_unusable_entries_are_refused(self):
        for arguments in (("family",), ("../family", START), ("Family", START),
                          ("family", "https://10.0.0.1/"), ("family", START, "--max-pages", 0),
                          ("family", START, "--into", "other"), ("family", START, "--into=other"),
                          ("family", START, "--output", "/tmp/x"), ("family", START, "--plan"),
                          ("family", START, "--resume", "x"), ("family", START, "--refetch"),
                          ("family", START, "--outp", "x"), ("family", START, "--every", "5m"),
                          ("family", START, "--every", "0h"), ("family", START, "--every", "91d"),
                          ("family", "http://example.com/")):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.run_search("schedule", "add", *arguments), 2)
                self.assertNotIn("Traceback", self.errors)
        self.assertFalse(self.config.exists())

    def test_remove_keeps_the_pages(self):
        self.add()
        self.run_search("update")
        self.assertEqual(self.run_search("schedule", "remove", "family"), 0)
        self.assertEqual(self.pages(), 3)
        self.later(days=9)
        self.run_search("update")
        self.assertEqual(self.world.requests, [])
        self.assertEqual(self.run_search("schedule", "remove", "family"), 2)

    def test_unreadable_files_are_explained(self):
        self.add()
        for text in ("", "[]", "{}", '{"schema": "other"}'):
            self.config.write_text(text)
            with self.subTest(text=text):
                self.assertEqual(self.run_search("update"), 2)
                self.assertIn("schedule.json", self.errors)
                self.assertNotIn("Traceback", self.errors)
                self.run_search("list")
                self.assertNotIn("Traceback", self.errors)


class UpdateTests(ScheduleCase):
    def test_updates_run_when_they_are_due(self):
        self.add("--every", "1d")
        self.assertEqual(self.run_search("update"), 0)
        self.assertEqual(self.pages(), 3)
        for time, due in (({"hours": 1}, False), ({"hours": 22}, False),
                          ({"minutes": 52}, True), ({"hours": 2}, False)):
            self.later(**time)
            self.run_search("update")
            self.assertEqual(bool(self.world.requests), due, time)
        self.run_search("update", "family")
        self.assertTrue(self.world.requests)

    def test_a_run_goes_on_where_the_last_one_stopped(self):
        self.add("--max-pages", 1)
        paths = []
        for _ in range(3):
            self.assertEqual(self.run_search("update"), 0)
            paths.append(self.world.paths[1:])
            self.later(days=1)
        self.assertEqual(paths, [["/"], ["/a"], ["/b"]])
        self.assertEqual((self.pages(), self.result()["finished"]), (3, True))
        self.assertFalse((self.state / "family.progress.json").exists())
        self.run_search("update")
        self.assertEqual(self.world.paths[1:], ["/"])

    def test_saved_progress_holds_no_page_text(self):
        self.add("--max-pages", 1)
        self.run_search("update")
        saved = self.state / "family.progress.json"
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("synthetic", saved.read_text())
        self.assertIn("more pages follow", self.listing())

    def test_damaged_progress_means_starting_again(self):
        self.add("--max-pages", 1)
        self.run_search("update")
        (self.state / "family.progress.json").write_text("{")
        self.later(days=1)
        self.assertEqual(self.run_search("update"), 0)
        self.assertEqual(self.world.paths[1:], ["/"])

    def test_a_changed_entry_starts_again(self):
        self.add("--max-pages", 1)
        self.run_search("update")
        self.add("--max-pages", 2)
        self.run_search("update")
        self.assertEqual(self.world.paths[1:], ["/", "/a"])

    def test_pages_that_were_not_stored_are_not_skipped_later(self):
        self.add("--max-pages", 1)
        with patch("library.store.Collection.add", side_effect=OSError("full")):
            self.assertEqual(self.run_search("update"), 1)
        self.assertFalse((self.state / "family.progress.json").exists())
        self.later(days=1)
        self.run_search("update")
        self.assertEqual((self.world.paths[1:], self.pages()), (["/"], 1))

    def test_one_failure_does_not_stop_the_others(self):
        self.run_search("schedule", "add", "broken", OTHER)
        self.add()

        def build(scope, *arguments, **options):
            if "other.com" in scope.hosts:
                raise AssertionError("defect")
            return self.build(scope, *arguments, **options)
        self.assertEqual(self.run_search("update", build=build), 1)
        self.assertEqual(self.pages(), 3)
        self.assertEqual(self.result()["result"], "updated")

    def test_only_one_update_runs_at_a_time(self):
        self.add()
        with Schedule().lock():
            for arguments in (("update",), ("schedule", "remove", "family"),
                              ("schedule", "add", "family", START)):
                self.assertEqual(self.run_search(*arguments), 75)
        self.assertEqual(self.world.requests, [])

    def test_stopping_ends_the_whole_update(self):
        self.add()
        self.run_search("schedule", "add", "second", START)
        fetch = World.get

        def interrupt(world, *arguments):
            os.kill(os.getpid(), signal.SIGTERM)
            return fetch(world, *arguments)
        with patch.object(World, "get", interrupt):
            self.assertEqual(self.run_search("update"), 130)
        self.assertEqual(self.result()["result"], "stopped")
        self.assertNotIn("Updating second", self.errors)


class FailureTests(ScheduleCase):
    def fail(self):
        self.add("--every", "1d")
        self.world.pages[START] = TransportError("timeout")
        self.assertEqual(self.run_search("update"), 1)

    def test_a_failure_is_visible_and_tried_again_sooner(self):
        self.fail()
        self.assertEqual(self.run_search("schedule"), 1)
        self.assertIn("Needs attention, failed: Skipped: timeout 1.", self.shown)
        for command in (("list",), ("search", "family", "river")):
            self.run_search(*command)
            self.assertIn("Updates need attention: family.", self.errors)
        self.later(hours=5)
        self.run_search("update")
        self.assertEqual(self.world.requests, [])
        self.later(hours=1)
        self.world.pages[START] = article("home")
        self.assertEqual(self.run_search("update"), 0)
        self.assertEqual(self.run_search("schedule"), 0)
        self.run_search("list")
        self.assertEqual(self.errors, "")

    def test_the_reason_for_not_starting_is_kept(self):
        self.add()
        self.assertEqual(self.run_search("update", build=RuntimeError("no sandbox")), 1)
        self.assertEqual(self.result()["message"], "no sandbox")

    def test_updates_that_do_not_run_are_visible(self):
        self.add("--every", "1d")
        self.assertEqual(self.run_search("schedule"), 0)
        self.later(hours=25)
        self.assertEqual(self.run_search("schedule"), 1)
        self.assertIn("late: updates are not running", self.shown)
        self.run_search("update")
        self.later(hours=47)
        self.assertEqual(self.run_search("schedule"), 0)
        self.later(hours=2)
        self.assertEqual(self.run_search("schedule"), 1)

    def test_what_was_left_may_be_unreadable(self):
        self.add("--max-pages", 2)
        self.world.pages[f"{SITE}/b"] = (404, {}, b"")
        self.run_search("update")
        self.later(days=1)
        self.assertEqual(self.run_search("update"), 0)
        self.assertEqual(self.result()["result"], "updated")


class TimerTests(ScheduleCase):
    def setUp(self):
        super().setUp()
        self.units = [self.folder / f".config/systemd/user/goreecloud-search-update.{kind}"
                      for kind in ("service", "timer")]

    def install(self):
        command = self.folder / ".local/bin/gc-search"
        command.parent.mkdir(parents=True)
        command.touch(0o700)

    def test_on_and_off(self):
        self.assertEqual(self.run_search("schedule", "on"), 2)
        self.install()
        self.assertEqual(self.run_search("schedule", "on"), 0)
        self.assertEqual(self.calls, [("daemon-reload",),
                                      ("enable", "goreecloud-search-update.timer"),
                                      ("restart", "goreecloud-search-update.timer")])
        self.assertTrue(all(unit.exists() for unit in self.units))
        self.assertIn("Automatic updates are on.", self.listing())
        self.assertEqual(self.run_search("schedule", "off"), 0)
        self.assertIn(("disable", "--now", "goreecloud-search-update.timer"), self.calls)
        self.assertFalse(any(unit.exists() for unit in self.units))
        self.assertEqual(self.run_search("schedule", "off"), 0)

    def test_foreign_units_are_never_changed(self):
        self.install()
        self.units[0].parent.mkdir(parents=True)
        self.units[0].write_text("[Service]\nExecStart=/mine\n")
        for command in ("on", "off"):
            self.assertEqual(self.run_search("schedule", command), 2)
        self.assertIn("/mine", self.units[0].read_text())
        self.assertEqual(self.calls, [])

    @unittest.skipUnless(shutil.which("systemd-analyze"), "needs systemd")
    def test_systemd_accepts_the_units(self):
        self.install()
        self.run_search("schedule", "on")
        done = subprocess.run(
            ["systemd-analyze", "--user", "verify", *map(str, self.units)], check=False,
            capture_output=True, text=True, env={"HOME": str(self.folder), "PATH": "/usr/bin:/bin",
                                                 "XDG_RUNTIME_DIR": str(self.folder)})
        self.assertNotIn("goreecloud-search-update", done.stderr + done.stdout)


if __name__ == "__main__":
    unittest.main()
