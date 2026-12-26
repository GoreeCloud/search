"""The container files, and what the page needs to know inside a container."""
import os
import re
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from cli import jobs
from test_web_page import PageCase
from webapp.server import Server

ROOT = Path(__file__).resolve().parents[1]


class FileTests(unittest.TestCase):
    def setUp(self):
        self.compose = (ROOT / "deploy/compose.yaml").read_text()
        self.build = (ROOT / "deploy/Containerfile").read_text()

    def test_every_value_has_an_example(self):
        used = set(re.findall(r"\$\{(\w+)", self.compose))
        example = (ROOT / "deploy/.env.example").read_text()
        self.assertEqual(used, set(re.findall(r"^(\w+)=", example, re.M)))

    def test_the_program_is_complete(self):
        """Whatever has code is either in the image or knowingly left out."""
        listed = {line[1:] for line in (ROOT / "deploy/Containerfile.dockerignore").read_text()
                  .splitlines() if line.startswith("!")}
        with_code = {path.parent.name for path in ROOT.glob("*/*.py")}
        self.assertEqual(with_code - listed, {"benchmarks", "scripts", "tests"})
        self.assertTrue(all((ROOT / name).exists() for name in listed))

    def test_restrictions_stay(self):
        for line in ("\n    read_only: true\n", "cap_drop: [ALL]", "no-new-privileges:true",
                     "pids_limit: 64", "mem_limit: 1g", "/goreecloud/search, read_only: true"):
            self.assertIn(line, self.compose)
        self.assertEqual(self.compose.count("create_host_path: false"), 4)
        self.assertNotRegex(self.compose, r"(?m)^\s*(ports|expose|privileged|devices|cap_add):")
        self.assertRegex(self.build, r"(?m)^FROM \S+@sha256:[0-9a-f]{64}$")
        self.assertIn("--require-hashes", self.build)
        self.assertIn("pip uninstall --yes --quiet pip\n", self.build)
        self.assertIn("chmod -R a+rX /opt/search", self.build)  # A clone can be private.
        self.assertRegex(self.build, r"(?m)^USER 65534:65534$")


class CrawlsAreOnTests(unittest.TestCase):
    def test_units_count_where_there_are_any(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"HOME": home}):
            mark = Path(home, ".local/state/goreecloud/search/crawls.on")
            mark.parent.mkdir(parents=True)
            self.assertFalse(jobs.are_on())
            mark.touch()
            self.assertTrue(jobs.are_on())
            units = Path(home, ".config/systemd/user")
            units.mkdir(parents=True)
            self.assertFalse(jobs.are_on())
            for name in ("service", "path"):
                (units / f"goreecloud-search-jobs.{name}").touch()
            mark.unlink()
            self.assertTrue(jobs.are_on())


class SocketTests(PageCase):
    def test_a_socket_in_use_is_never_taken_over(self):
        folder = self.folder / "socket"
        folder.mkdir(mode=0o700)
        path = folder / "search.sock"
        stopped = threading.Event()
        with Server(self.page, path) as first:
            serving = threading.Thread(target=first.serve_until, args=(stopped.is_set,))
            serving.start()
            try:
                with self.assertRaisesRegex(ValueError, "already serves"):
                    Server(self.page, path)
                with socket.socket(socket.AF_UNIX) as visitor:
                    visitor.connect(str(path))
            finally:
                stopped.set()
                serving.join()


if __name__ == "__main__":
    unittest.main()
