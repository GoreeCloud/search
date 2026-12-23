"""The installer, with real files and small stand-ins for building."""
import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("install", ROOT / "scripts/install.py")
install = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(install)


class InstallTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.folder = self.home / "opt/search"
        self.command = self.home / "bin/gc-search"
        self.here = install.Installation(self.folder, self.command)

    def version(self, name, complete=True):
        python = self.folder / "versions" / name / "venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text(f'#!/bin/sh\necho "{name} $PYTHONPATH $*"\n')
        python.chmod(0o700)
        if complete:
            (self.folder / "versions" / name / "complete").touch()

    def run_command(self):
        return subprocess.run([str(self.command), "search", "a b"], cwd="/", check=True,
                              capture_output=True, text=True).stdout.strip()

    def test_switching_back_and_forth(self):
        self.version("one")
        self.version("two")
        for name in ("one", "two", "one"):
            self.here.use(name)
            root = (self.folder / "versions" / name).resolve()
            self.assertEqual(self.run_command(), f"{name} {root}/source/engines/trafilatura:"
                             f"{root}/source -P -B -m cli.main search a b")
            self.assertEqual(self.here.active(), name)
        self.assertEqual(self.command.stat().st_mode & 0o777, 0o700)
        self.assertEqual([path.name for path in self.command.parent.iterdir()], ["gc-search"])

    def test_only_complete_versions_are_used(self):
        self.version("half", complete=False)
        for name in ("half", "absent", "../.."):
            with self.assertRaises(install.Refused):
                self.here.use(name)
        self.assertFalse(self.command.exists())

    def test_two_versions_are_kept(self):
        for number, name in enumerate(("one", "two", "three")):
            self.version(name)
            self.here.use(name)
            os.utime(self.folder / "versions" / name / "complete", (number, number))
        self.assertEqual(self.here.keep_two(), ["one"])
        self.assertEqual(self.here.ready(), ["two", "three"])
        self.assertIn("three", self.run_command())

    def test_the_version_in_use_is_kept_after_going_back(self):
        for number, name in enumerate(("one", "two", "three")):
            self.version(name)
            os.utime(self.folder / "versions" / name / "complete", (number, number))
        self.here.use("one")
        self.assertEqual(self.here.keep_two(), ["two"])
        self.assertIn("one", self.run_command())

    def test_a_foreign_command_is_never_replaced(self):
        self.version("one")
        self.command.parent.mkdir(parents=True)
        self.command.write_text("#!/bin/sh\necho mine\n")
        for action in (lambda: self.here.use("one"), self.here.remove):
            with self.assertRaises(install.Refused):
                action()
        self.assertIn("mine", self.command.read_text())
        target = self.home / "target"
        target.write_text(install.MARK)
        self.command.unlink()
        self.command.symlink_to(target)
        with self.assertRaises(install.Refused):
            self.here.use("one")
        self.assertTrue(self.command.is_symlink())

    def test_removal_leaves_everything_else(self):
        self.version("one")
        self.here.use("one")
        kept = self.home / ".local/share/goreecloud/search/family.sqlite3"
        kept.parent.mkdir(parents=True)
        kept.write_text("pages")
        other = self.folder / "notes"
        other.write_text("mine")
        self.here.remove()
        self.assertFalse(self.command.exists() or self.here.versions.exists())
        self.assertEqual((kept.read_text(), other.read_text()), ("pages", "mine"))
        other.unlink()
        self.here.remove()
        self.assertFalse(self.folder.exists())

    def test_removal_turns_automatic_updates_off_first(self):
        self.version("one")
        self.here.use("one")
        timer = self.home / "goreecloud-search-update.timer"
        with (patch.object(install, "DEFAULT_COMMAND", self.command),
              patch.object(install, "UNITS", self.home), patch.object(install, "run") as run):
            self.here.remove()
            run.assert_not_called()
            self.version("one")
            self.here.use("one")
            timer.touch()
            run.side_effect = lambda *words: self.assertTrue(self.command.exists())
            self.here.remove()
        run.assert_called_once_with(self.command, "schedule", "off")
        self.assertFalse(self.command.exists())

    def test_a_failed_build_is_never_marked_complete(self):
        real = install.run

        def failing(*command, **options):
            if "pip" in command:
                raise install.Refused("no packages")
            return real(*command, **options) if command[0] == "git" else ""
        source = self.home / "source"
        source.mkdir()
        git = ("git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@example.com")
        (source / "file").write_text("x")
        for command in (("init", "-q"), ("add", "."), ("commit", "-q", "-m", "x")):
            subprocess.run([*git, *command], check=True)
        with (patch.object(install, "SOURCE", source), patch.object(install, "run", failing),
              self.assertRaises(install.Refused)):
            self.here.build("HEAD", None, False)
        self.assertEqual((self.here.ready(), self.here.active()), ([], None))


if __name__ == "__main__":
    unittest.main()
