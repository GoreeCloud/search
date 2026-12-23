"""The guided setup, with invented answers. No test here uses the network."""
import contextlib
import io
import os
import pty
import re
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from cli import setup
from cli.main import main
from cli.settings import Settings, read_settings
from library.store import Library
from transports.live import NotReady, read_operator_networks, shares_address

ROOT = Path(__file__).resolve().parents[1]
LOOKUP = "https://address.example.org/"
SERVICE = "https://searxng.example.org/"


class SetupCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.config = self.home / ".config/goreecloud/search"
        self.settings = self.config / "settings.toml"
        self.operator = self.config / "operator-networks.txt"
        self.crawls, self.built = [], []
        for change in (patch.dict(os.environ, {"HOME": folder.name}),
                       patch("cli.setup.live_crawler", side_effect=self.build),
                       patch("cli.setup.crawl.main", side_effect=self.crawl)):
            change.start()
            self.addCleanup(change.stop)
        self.status = 0

    def build(self, scope, operator, *, address_lookup):
        self.built.append((operator, address_lookup and address_lookup.url))

    def crawl(self, arguments, *, prog):
        self.crawls.append(arguments)
        return self.status

    def answer(self, *answers, networks=("192.168.1.0/24",)):
        """Answer in order, then leave as Ctrl+D does. Return the status and the text."""
        shown, waiting = io.StringIO(), list(answers)

        def reply(question):
            print(question)
            if not waiting:
                raise EOFError
            given = waiting.pop(0)
            if isinstance(given, type):
                raise given
            return given

        with (patch("builtins.input", side_effect=reply),
              patch("sys.stdin.isatty", return_value=True, create=True),
              patch("cli.setup.attached_networks", return_value=list(networks)),
              contextlib.redirect_stdout(shown), contextlib.redirect_stderr(shown)):
            status = main(["setup"])
        self.assertEqual(waiting, [], shown.getvalue())
        return status, shown.getvalue()

    def files(self):
        return sorted(str(path.relative_to(self.home)) for path in self.home.rglob("*")
                      if path.is_file())


class FirstUseTests(SetupCase):
    def test_everything_is_prepared(self):
        self.addCleanup(os.umask, os.umask(0))
        status, shown = self.answer(
            "", "93.184.215.0/24, 2606:4700::1", "address.example.org", "searxng.example.org",
            "en-US", "yes", "yes", "")
        self.assertEqual(status, 0)
        self.assertEqual(read_settings(), Settings(
            address_lookup=LOOKUP, web_search=SERVICE.rstrip("/"), web_language="en-US"))
        self.assertEqual(read_operator_networks(self.operator),
                         ["93.184.215.0/24", "2606:4700::1/128"])
        for path in (self.settings, self.operator):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.built, [(self.operator, LOOKUP)])
        self.assertEqual(self.crawls, [])
        self.assertIn("Step 5 of 5", shown)
        self.assertIn("This asks address.example.org for your address", shown)
        self.assertIn("gc-search web WORDS", shown)
        self.assertNotIn("93.184.215.0", shown.partition("Check your answers")[2])

    def test_the_least(self):
        status, shown = self.answer("", "none", "", "", "")
        self.assertEqual(status, 0)
        self.assertEqual(read_settings(), Settings())
        self.assertEqual(read_operator_networks(self.operator), ["192.0.2.0/24"])
        self.assertIn("Addresses you own    0", shown)
        self.assertIn("none, so crawls do not start", shown)
        self.assertIn("Crawls still need a page that tells your address", shown)
        self.assertNotIn("gc-search web WORDS", shown)
        self.assertEqual(self.built, [])

    def test_a_computer_with_its_own_public_address(self):
        status, shown = self.answer("", "none", "none", "yes", "yes", "",
                                    networks=("8.8.4.4/32", "10.0.0.0/8"))
        self.assertEqual(status, 0)
        self.assertIn("Step 4 of 4", shown)
        self.assertNotIn("Your shared address\n", shown)
        self.assertEqual(self.built, [(self.operator, None)])
        self.assertTrue(shares_address(["192.168.1.0/24", "2606:4700::/64"]))

    def test_nothing_is_written_before_the_last_answer(self):
        complete = ["", "93.184.215.14", LOOKUP, SERVICE, "en", "no"]
        for length in range(len(complete) + 1):
            for end in ([KeyboardInterrupt], []):
                if length == len(complete) and end:
                    continue
                with self.subTest(length=length, end=end):
                    status, shown = self.answer(*complete[:length], *end)
                    self.assertEqual(status, 130)
                    self.assertIn("Nothing was changed.", shown)
                    self.assertEqual(self.files(), [])
        self.assertEqual((self.built, self.crawls), ([], []))

    def test_going_back_keeps_the_answers(self):
        status, _ = self.answer("back", "~/kept", "93.184.215.14", "BACK", "",
                                LOOKUP, SERVICE, "back", "", "", "de", "back", "none", "yes", "no")
        self.assertEqual(status, 0)
        self.assertEqual(read_settings(), Settings(collections="~/kept", address_lookup=LOOKUP))
        self.assertEqual(read_operator_networks(self.operator), ["93.184.215.14/32"])

    def test_wrong_answers_are_explained(self):
        occupied = self.home / "file"
        occupied.touch()
        status, shown = self.answer(
            "relative", str(occupied), "~nobody-has-this-name/x", "\x1b[2J", "",
            "", "93.184.215.14/24", "house", "93.184.215.14",
            "http://address.example.org/", "https://10.0.0.1/", LOOKUP,
            "http://searxng.example.org/", "https://", SERVICE, "English", "en",
            "perhaps", "yes", "no")
        self.assertEqual(status, 0)
        self.assertEqual(read_settings(), Settings(address_lookup=LOOKUP, web_search=SERVICE))
        for text in ("Name a folder that starts with", "Please use plain text", "host bits set",
                     "Name at least one", "starts with https://", "needs a plain https://",
                     "web_language must look like", "Please answer yes or no"):
            self.assertIn(text, shown)
        self.assertEqual(self.built, [])


class LaterTests(SetupCase):
    OLD = ('collections = "~/pages"\nweb_search = "https://searxng.example.org/"\n'
           '# mine\nweb_engines = "google cse, yahoo"\nweb_search_address = "192.0.2.10"\n')

    def setUp(self):
        super().setUp()
        self.config.mkdir(parents=True)
        self.settings.write_text(self.OLD)
        self.operator.write_text("# Paris\n93.184.215.0/24 # web")

    def test_enter_changes_nothing(self):
        status, shown = self.answer("", "", "", "", "", "", networks=("8.8.4.4/32",))
        self.assertEqual(status, 0)
        self.assertIn("Everything stays as it was.", shown)
        self.assertIn("The file names 1 now", shown)
        self.assertNotIn("93.184.215.0", shown)
        self.assertEqual(self.settings.read_text(), self.OLD)
        self.assertEqual(self.operator.read_text(), "# Paris\n93.184.215.0/24 # web")
        self.assertEqual(len(self.files()), 2)

    def test_changes_keep_the_rest_and_a_copy(self):
        status, shown = self.answer("", "93.184.215.0/24 93.184.216.1 93.184.216.1", LOOKUP, "",
                                    "de", "yes", "no")
        self.assertEqual(status, 0)
        self.assertEqual(read_settings(), Settings(
            collections="~/pages", address_lookup=LOOKUP, web_search=SERVICE, web_language="de",
            web_engines="google cse, yahoo", web_search_address="192.0.2.10"))
        self.assertEqual(self.operator.read_text(),
                         "# Paris\n93.184.215.0/24 # web\n93.184.216.1/32\n")
        (copy,) = self.config.glob("settings.toml.before-*")
        self.assertEqual(copy.read_text(), self.OLD)
        self.assertEqual(copy.stat().st_mode & 0o777, 0o600)
        self.assertIn(str(copy), shown)

    def test_web_search_can_be_turned_off(self):
        self.answer("", "none", "none", "none", "yes")
        self.assertIsNone(read_settings().web_search)
        self.assertEqual(self.operator.read_text(), "# Paris\n93.184.215.0/24 # web")

    def test_having_none_can_change(self):
        self.operator.write_text(f"{setup.NO_NETWORKS}\n")
        shown = self.answer("", "93.184.216.1", "none", "", "", "yes")[1]
        self.assertIn("You said that you have none.", shown)
        self.assertIn("Addresses you own    1", shown)
        self.assertEqual(read_operator_networks(self.operator),
                         ["192.0.2.0/24", "93.184.216.1/32"])

    def test_links_stay_links(self):
        real = self.home / "real.toml"
        self.settings.rename(real)
        self.settings.symlink_to(real)
        self.answer("", "", LOOKUP, "", "", "yes", "no")
        self.assertTrue(self.settings.is_symlink())
        self.assertIn(LOOKUP, real.read_text())

    def test_a_failed_save_is_reported(self):
        with patch("cli.setup.os.replace", side_effect=OSError(28, "No space left")):
            status, shown = self.answer("", "", LOOKUP, "", "", "yes")
        self.assertEqual(status, 2)
        self.assertIn("could not be saved", shown)
        self.assertEqual(self.settings.read_text(), self.OLD)
        self.assertEqual(len(self.files()), 2)

    def test_damaged_files_stop_it_first(self):
        for path, text in ((self.settings, "colour = 1"), (self.operator, "house")):
            with self.subTest(path=path.name):
                kept = path.read_text()
                path.write_text(text)
                status, shown = self.answer()
                self.assertEqual(status, 2)
                self.assertIn(f"Setup cannot start: {path}: ", shown)
                self.assertEqual(path.read_text(), text)
                path.write_text(kept)

    def test_what_does_not_change_by_itself_is_said(self):
        with Library(self.home / "pages").open("old", create=True):
            pass
        unit = self.home / ".config/systemd/user/goreecloud-search-site.service"
        unit.parent.mkdir(parents=True)
        unit.touch()
        shown = self.answer("~/new", "", "none", "", "", "yes")[1]
        self.assertIn(f"still in {self.home / 'pages'}", shown)
        self.assertIn("The web page still uses the earlier settings", shown)
        self.assertNotIn("The API still", shown)


class GuidanceTests(SetupCase):
    START = ("", "none", LOOKUP, "none", "yes", "yes")

    def test_a_first_website(self):
        with patch("cli.setup.library.main") as search:
            status, shown = self.answer(*self.START, "www.example.org", "-river \"a bank\"")
        self.assertEqual(status, 0)
        self.assertEqual(self.crawls, [["https://www.example.org/", "--into", "example-org",
                                        "--max-pages", "10"]])
        self.assertEqual(search.call_args.args[0],
                         ["search", "example-org", "--", "-river \"a bank\""])
        self.assertIn("$ gc-search crawl https://www.example.org/ --into example-org", shown)

    def test_words_that_look_like_an_option(self):
        with Library(self.home / ".local/share/goreecloud/search").open("example-org",
                                                                        create=True):
            pass
        shown = self.answer(*self.START, "example.org", "river -bank")[1]
        self.assertIn("0 found", shown)

    def test_a_website_that_does_not_work(self):
        self.status = 1
        shown = self.answer(*self.START, "http://example.org/", "localhost", "example.org", "")[1]
        self.assertEqual(len(self.crawls), 1)
        self.assertIn("https:// address", shown)
        self.assertIn("Try another website", shown)
        self.status = 130
        self.assertEqual(self.answer("", "", "", "", "yes", "yes", "example.org")[0], 0)

    def test_leaving_after_saving(self):
        for end in ([], ["back"], [KeyboardInterrupt]):
            with self.subTest(end=end):
                self.settings.unlink(missing_ok=True)
                self.operator.unlink(missing_ok=True)
                status, shown = self.answer(*self.START, *end)
                self.assertEqual(status, 0)
                self.assertTrue(self.settings.exists())
                self.assertNotIn("Nothing was changed", shown)

    def test_a_computer_that_cannot_crawl_yet(self):
        for error in (NotReady("The address lookup failed: timeout."), RuntimeError("no sandbox"),
                      OSError(2, "missing"), ValueError("bad")):
            with self.subTest(error=error), patch("cli.setup.live_crawler", side_effect=error):
                self.settings.unlink(missing_ok=True)
                self.operator.unlink(missing_ok=True)
                status, shown = self.answer(*self.START)
                self.assertEqual(status, 0)
                self.assertIn("Crawls cannot start yet", shown)
                self.assertIn("What you can do next", shown)
        self.assertEqual(self.crawls, [])


class CommandTests(SetupCase):
    def test_it_needs_a_terminal(self):
        with (contextlib.redirect_stderr(io.StringIO()) as shown,
              patch("sys.stdin", io.StringIO("\n" * 9))):
            self.assertEqual(main(["setup"]), 2)
        self.assertIn("needs a terminal", shown.getvalue())
        self.assertEqual(self.files(), [])

    def test_it_starts_by_itself_only_the_first_time(self):
        with patch("cli.setup.main", return_value=7) as started, \
                patch("cli.main.library.main", return_value=8):
            for on_terminal, exists, given, status in (
                    (True, False, [], 7), (False, False, [], 8), (True, False, ["list"], 8),
                    (True, True, [], 8), (True, True, ["setup"], 7)):
                with self.subTest(terminal=on_terminal, exists=exists, given=given), \
                        patch("sys.stdin.isatty", return_value=on_terminal, create=True), \
                        patch("sys.stdout.isatty", return_value=on_terminal, create=True):
                    if exists:
                        self.config.mkdir(parents=True, exist_ok=True)
                        self.settings.touch()
                    self.assertEqual(main(given), status)
        self.assertEqual(started.call_count, 2)

    def test_other_commands_point_to_it(self):
        with contextlib.redirect_stderr(io.StringIO()) as shown:
            self.assertEqual(main(["web", "river"]), 2)
            self.assertEqual(main(["list"]), 0)
        self.assertIn("gc-search setup", shown.getvalue())
        self.assertIn("There are no collections yet", shown.getvalue())

    def test_in_a_real_terminal(self):
        """The whole program without arguments, as a person starts it."""
        known = {"Folder": "", "networks": "none", "tells your address": "none",
                 "Address of the server": "none", "Save this?": "yes", "can start?": "no"}
        control, terminal = pty.openpty()
        self.addCleanup(os.close, control)
        process = subprocess.Popen(
            [sys.executable, "-B", "-m", "cli.main"], cwd=ROOT, stdin=terminal, stdout=terminal,
            stderr=terminal, env={**os.environ, "HOME": str(self.home), "TERM": "dumb"})
        os.close(terminal)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        shown, seen, limit = "", 0, time.monotonic() + 60
        while time.monotonic() < limit:
            if not select.select([control], [], [], 0.5)[0]:
                continue
            try:
                shown += os.read(control, 4096).decode()
            except OSError:  # The other side has closed.
                break
            question = re.search(r"[^\n]*: $", shown[seen:])  # Or a part of what is coming.
            for text, reply in known.items():
                if question and text in question[0]:
                    seen = len(shown)
                    os.write(control, f"{reply}\n".encode())
                    break
        self.assertEqual(process.wait(10), 0, shown)
        self.assertIn("What you can do next", shown)
        self.assertEqual(self.files(), [".config/goreecloud/search/operator-networks.txt",
                                        ".config/goreecloud/search/settings.toml"])


if __name__ == "__main__":
    unittest.main()
