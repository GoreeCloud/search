"""The crawl command over an in-memory site. No test here uses the network."""
import contextlib
import io
import json
import os
import signal
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.crawl import main
from cli.main import main as search_main
from crawling.job import TransportError
from library.store import Library
from test_crawl_job import SITE, World, article
from transports.live import NotReady

START = f"{SITE}/"


class CommandCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.output = self.folder / "report.json"
        self.world = World({START: article("home", "/a", "/b", "https://other.com/"),
                            f"{SITE}/a": article("river"), f"{SITE}/b": article("forest")})
        self.built = []
        home = patch.dict(os.environ, {"HOME": str(self.folder)})
        home.start()
        self.addCleanup(home.stop)

    def build(self, scope, operator_networks, *, address_lookup, limits, known, cancelled,
              progress):
        self.built.append((scope, operator_networks, address_lookup, limits))
        return self.world.crawler(scope=scope, limits=limits, known=known,
                                  cancelled=cancelled, progress=progress)

    def run_command(self, *arguments, build=None):
        errors = io.StringIO()
        with (patch("cli.crawl.live_crawler", side_effect=build or self.build),
              contextlib.redirect_stderr(errors), contextlib.redirect_stdout(errors)):
            try:
                status = main([str(argument) for argument in arguments])
            except SystemExit as stop:
                status = stop.code
        return status, errors.getvalue()

    def crawl(self, *arguments, **options):
        return self.run_command(START, "--output", self.output, *arguments, **options)


class CrawlTests(CommandCase):
    def test_report(self):
        self.addCleanup(os.umask, os.umask(0))
        status, shown = self.crawl()
        self.assertEqual(status, 0)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        report = json.loads(self.output.read_text())
        self.assertEqual(report["schema"], "goreecloud.search.crawl-report/1")
        self.assertEqual((report["start"], report["stopped"]), ([START], "complete"))
        self.assertEqual(report["scope"]["hosts"], ["example.com"])
        self.assertEqual(report["limits"]["max_pages"], 20)
        self.assertEqual([page["url"] for page in report["pages"]],
                         [START, f"{SITE}/a", f"{SITE}/b"])
        self.assertIn("synthetic river record", report["pages"][1]["text"])
        self.assertEqual(report["links_rejected"], {"host_out_of_scope": 1})
        self.assertEqual((report["pending"], report["robots_failures"]), ([], {}))
        self.assertIn("Hosts: example.com\n", shown)
        self.assertIn("20 pages, 90 requests, depth 2, 10 sitemaps, 300 s, 32 MiB, 1 s", shown)
        self.assertIn(f"200 extracted {SITE}/a", shown)
        self.assertIn("Pages: 3.", shown)
        self.assertNotIn("synthetic river record", shown)

    def test_choices_reach_the_crawler(self):
        self.crawl("--include-subdomains", "--allow-http", "--path-prefix", "/", "--max-pages", 2,
                   "--max-depth", 0, "--max-seconds", 9, "--delay", 2,
                   "--operator-networks", "/private/list",
                   "--address-lookup", "https://address.example.com/x")
        scope, operator, lookup, limits = self.built[0]
        self.assertTrue(scope.include_subdomains and scope.allow_http)
        self.assertEqual((limits.max_pages, limits.max_requests, limits.max_depth,
                          limits.max_seconds, limits.min_delay), (2, 18, 0, 9, 2))
        self.assertEqual((operator, lookup.url),
                         (Path("/private/list"), "https://address.example.com/x"))

    def test_default_operator_file_is_in_the_home_folder(self):
        self.crawl()
        self.assertEqual(self.built[0][1],
                         Path.home() / ".config/goreecloud/search/operator-networks.txt")

    def test_no_page_is_a_failure_with_a_report(self):
        self.world.pages[START] = TransportError("timeout")
        status, shown = self.crawl()
        self.assertEqual(status, 1)
        self.assertIn("Skipped: timeout 1.", shown)
        self.assertEqual(json.loads(self.output.read_text())["pages"], [])


class CollectionTests(CommandCase):
    def names(self, query="synthetic"):
        with Library(self.folder / ".local/share/goreecloud/search").open("family") as found:
            return [hit.url.removeprefix(SITE) for hit in found.search(query).hits]

    def test_straight_into_a_collection(self):
        status, shown = self.run_command(START, "--into", "family")
        self.assertEqual(status, 0)
        self.assertIn("Collection family: 3 added", shown)
        self.assertCountEqual(self.names(), ["/", "/a", "/b"])
        self.world.pages[f"{SITE}/a"] = (404, {}, b"")
        self.world = World({**self.world.pages})
        self.assertIn("1 withdrawn", self.run_command(START, "--into", "family")[1])
        self.assertCountEqual(self.names(), ["/", "/b"])

    def test_both_destinations(self):
        self.assertEqual(self.crawl("--into", "family")[0], 0)
        self.assertEqual((len(json.loads(self.output.read_text())["pages"]),
                          len(self.names())), (3, 3))

    def test_a_bad_collection_stops_before_any_request(self):
        for name in ("../family", "Family"):
            self.assertEqual(self.run_command(START, "--into", name)[0], 2)
        self.assertEqual(self.world.requests, [])

    def test_the_report_survives_a_failed_collection(self):
        with patch("library.store.Collection.add", side_effect=sqlite3.OperationalError("full")):
            status, shown = self.crawl("--into", "family")
        self.assertEqual(status, 2)
        self.assertIn("The collection family cannot be used: full", shown)
        self.assertEqual(len(json.loads(self.output.read_text())["pages"]), 3)


class SettingsTests(CommandCase):
    def write(self, text):
        path = self.folder / ".config/goreecloud/search/settings.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_settings_are_defaults_that_options_override(self):
        self.write(f'collections = "{self.folder}/elsewhere"\n'
                   'operator_networks = "/private/list"\n'
                   'address_lookup = "https://address.example.com/x"\n')
        self.run_command(START, "--into", "family")
        self.assertEqual((self.built[0][1], self.built[0][2].url),
                         (Path("/private/list"), "https://address.example.com/x"))
        self.assertTrue((self.folder / "elsewhere/family.sqlite3").exists())
        self.run_command(START, "--into", "family", "--operator-networks", "/other",
                         "--address-lookup", "https://address.example.com/y")
        self.assertEqual((self.built[1][1], self.built[1][2].url),
                         (Path("/other"), "https://address.example.com/y"))
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(search_main(["list"]), 0)
        self.assertEqual(shown.getvalue(), "family  3 pages\n")

    def test_bad_settings_are_explained(self):
        for text in ("collections = 1", 'colections = "/x"', "[", 'collections = ""',
                     'address_lookup = "http://10.0.0.1/"'):
            self.write(text)
            with self.subTest(text=text):
                self.assertEqual(self.run_command(START, "--plan")[0], 2)
        self.write("nonsense")
        with contextlib.redirect_stderr(io.StringIO()) as shown:
            self.assertEqual(search_main(["list"]), 2)
        self.assertIn("settings.toml", shown.getvalue())


class CombinedCommandTests(CommandCase):
    def test_every_command_is_reachable(self):
        with (contextlib.redirect_stdout(io.StringIO()) as shown,
              contextlib.redirect_stderr(shown),
              patch("cli.main.REVISION_FILE", self.folder / "absent"),
              patch("cli.crawl.live_crawler", side_effect=self.build)):
            self.assertEqual(search_main(["crawl", START, "--into", "family"]), 0)
            self.assertEqual(search_main(["search", "family", "river"]), 0)
            self.assertEqual(search_main(["version"]), 0)
            for arguments in (["--help"], ["crawl", "--help"]):
                with self.assertRaises(SystemExit):
                    search_main(arguments)
        for text in ("1 found", "not installed", "gc-search crawl", "Show every collection"):
            self.assertIn(text, shown.getvalue())


class RefusalTests(CommandCase):
    def assert_nothing_happened(self):
        self.assertEqual(self.world.requests, [])
        self.assertFalse(self.output.exists())

    def test_plan_makes_no_request(self):
        for arguments in ((START, "--plan"), (START, "--plan", "--output", self.output)):
            status, shown = self.run_command(*arguments)
            self.assertEqual(status, 0)
            self.assertIn("Hosts: example.com", shown)
        self.assertEqual(self.built, [])
        self.assert_nothing_happened()

    def test_unusable_arguments(self):
        for arguments in ((), (START,), ("https://10.0.0.1/", "--plan"),
                          ("file:///etc/passwd", "--plan"), ("http://example.com/", "--plan"),
                          (START, "--plan", "--path-prefix", "/docs/"),
                          (START, "--plan", "--path-prefix", "docs"),
                          (START, "--plan", "--max-pages", 0),
                          (START, "--plan", "--max-pages", 10**9),
                          (START, "--plan", "--delay", 0.1),
                          (START, "--plan", "--max-seconds", "nan")):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.run_command(*arguments)[0], 2)
        self.assert_nothing_happened()

    def test_a_host_that_is_not_ready(self):
        for error in (NotReady("Add your address."), RuntimeError("no sandbox"),
                      FileNotFoundError(2, "missing"), ValueError("not a network")):
            with self.subTest(error=error):
                status, shown = self.crawl(build=error)
                self.assertEqual(status, 2)
                self.assertNotIn("Traceback", shown)
        self.assert_nothing_happened()

    def test_operator_file_is_required_by_the_real_assembly(self):
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            status = main([START, "--output", str(self.output), "--operator-networks",
                           str(self.folder / "absent")])
        self.assertEqual(status, 2)
        self.assertIn("The operator file cannot be used", errors.getvalue())
        self.assert_nothing_happened()

    def test_existing_output_is_kept(self):
        self.output.write_text("keep")
        self.assertEqual(self.crawl()[0], 2)
        self.assertEqual(self.output.read_text(), "keep")
        target = self.folder / "target"
        self.output.unlink()
        self.output.symlink_to(target)
        self.assertEqual(self.crawl()[0], 2)
        self.assertFalse(target.exists())
        self.assertEqual(self.world.requests, [])

    def test_a_defect_leaves_no_partial_report(self):
        self.world.pages[START] = KeyError("defect")
        with self.assertRaises(KeyError):
            self.crawl()
        self.assertFalse(self.output.exists())


class CancellationTests(CommandCase):
    def interrupting(self, *signals):
        fetch = self.world.get

        def get(destination, url, *arguments):
            if url.url == START:
                for number in signals:
                    os.kill(os.getpid(), number)
            return fetch(destination, url, *arguments)
        self.world.get = get
        before = [signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)]
        result = self.crawl()
        self.assertEqual(
            before, [signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)])
        return result

    def test_one_signal_keeps_the_report(self):
        for number in (signal.SIGINT, signal.SIGTERM):
            self.setUp()
            status, shown = self.interrupting(number)
            self.assertEqual(status, 130)
            self.assertIn("Stopping after the current page.", shown)
            report = json.loads(self.output.read_text())
            self.assertEqual((report["stopped"], len(report["pages"])), ("cancelled", 1))
            self.assertEqual(report["pending"], [[f"{SITE}/a", 1], [f"{SITE}/b", 1]])

    def test_a_second_signal_ends_at_once(self):
        status, shown = self.interrupting(signal.SIGINT, signal.SIGINT)
        self.assertEqual(status, 130)
        self.assertIn("Ended without a result.", shown)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
