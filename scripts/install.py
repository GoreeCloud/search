#!/usr/bin/env python3
"""Install, switch or remove the ``gc-search`` command for the current user.

Run it from a clone. It installs the committed files of one exact revision with
hash-locked dependencies, runs the tests there, and only then switches the
command over. The previous version is kept for ``--use``. Collections, settings
and the operator file are never changed or removed.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
LOCKS = ("engines/trafilatura/requirements-linux-x86_64.lock",
         "crawling/requirements-linux-x86_64.lock")
UNITS = Path.home() / ".config/systemd/user"
PARTS = {"goreecloud-search-update.timer": "schedule", "goreecloud-search-api.service": "api",
         "goreecloud-search-site.service": "site", "goreecloud-search-jobs.path": "jobs"}
DEFAULT_COMMAND = Path.home() / ".local/bin/gc-search"
MARK = "# Installed by GoreeCloud Search scripts/install.py"
LAUNCHER = f"""#!/bin/sh
{MARK}
root=$(readlink -f '@CURRENT@') || exit 1
PYTHONPATH="$root/source/engines/trafilatura:$root/source" \\
    exec "$root/venv/bin/python" -P -B -m cli.main "$@"
"""


class Refused(Exception):
    """Nothing was switched; the message says why."""


def run(*command: object, **options: object) -> str:
    done = subprocess.run([str(part) for part in command], check=False, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
    if done.returncode:
        raise Refused(f"{Path(str(command[0])).name} failed:\n{done.stdout[-3000:]}")
    return done.stdout.strip()


class Installation:
    def __init__(self, folder: Path, command: Path) -> None:
        self.versions = folder / "versions"
        self.current = folder / "current"
        self.command = command

    def check_command(self) -> None:
        if self.command.is_symlink() or (
                self.command.exists() and MARK not in self.command.read_text(errors="replace")):
            raise Refused(f"{self.command} belongs to something else.")

    def active(self) -> str | None:
        return self.current.resolve().name if self.current.is_symlink() else None

    def ready(self) -> list[str]:
        """Return complete versions, the most recently used last."""
        found = [path for path in self.versions.glob("*") if (path / "complete").exists()]
        return [path.name for path in sorted(found, key=lambda path: (
            path / "complete").stat().st_mtime_ns)]

    def build(self, revision: str, wheels: Path | None, test: bool) -> str:
        commit = run("git", "-C", SOURCE, "rev-parse", "--verify", f"{revision}^{{commit}}")
        name = commit[:12]
        target = self.versions / name
        if (target / "complete").exists():
            return name
        shutil.rmtree(target, ignore_errors=True)
        source = target / "source"
        source.mkdir(parents=True)
        with tempfile.TemporaryFile() as archive:
            subprocess.run(["git", "-C", str(SOURCE), "archive", commit], check=True,
                           stdout=archive)
            archive.seek(0)
            with tarfile.open(fileobj=archive) as files:
                files.extractall(source, filter="data")
        (source / "REVISION").write_text(f"{commit}\n")
        run(sys.executable, "-m", "venv", target / "venv")
        python = target / "venv/bin/python"
        offline = ("--no-index", "--find-links", wheels.resolve()) if wheels else ()
        run(python, "-m", "pip", "--isolated", "--disable-pip-version-check", "install",
            "--only-binary=:all:", "--require-hashes", *offline,
            *(part for lock in LOCKS for part in ("-r", source / lock)))
        if test:
            run(python, "-B", "-m", "unittest", "discover", "-s", "tests", cwd=source,
                env={**os.environ, "PYTHONPATH": "engines/trafilatura:."})
        (target / "complete").touch()
        return name

    def use(self, name: str) -> None:
        """Switch the command to a complete version in one step."""
        if name not in self.ready():
            raise Refused(f"Version {name} is not installed.")
        self.check_command()
        fresh = self.current.with_name(f".current.{os.getpid()}")
        fresh.symlink_to(Path("versions") / name)
        fresh.replace(self.current)
        (self.versions / name / "complete").touch()
        self.command.parent.mkdir(parents=True, exist_ok=True)
        launcher = self.command.with_name(f".{self.command.name}.{os.getpid()}")
        launcher.write_text(LAUNCHER.replace("@CURRENT@", str(self.current)))
        launcher.chmod(0o700)
        launcher.replace(self.command)

    def keep_two(self) -> list[str]:
        """Remove all but the active and the previous version."""
        old = self.ready()[:-2]
        for name in old:
            shutil.rmtree(self.versions / name)
        return old

    def remove(self) -> None:
        self.check_command()
        if self.command == DEFAULT_COMMAND and self.command.exists():
            for unit, part in PARTS.items():
                if (UNITS / unit).exists():
                    run(self.command, part, "off")  # It would only fail from now on.
        self.command.unlink(missing_ok=True)
        self.current.unlink(missing_ok=True)
        shutil.rmtree(self.versions, ignore_errors=True)
        if self.versions.parent.exists() and not any(self.versions.parent.iterdir()):
            self.versions.parent.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--revision", default="HEAD", help="commit to install (default: HEAD)")
    action.add_argument("--use", metavar="VERSION", help="switch to an installed version")
    action.add_argument("--list", action="store_true", help="show installed versions")
    action.add_argument("--remove", action="store_true", help="remove the program only")
    parser.add_argument("--wheels", type=Path, metavar="FOLDER",
                        help="take the locked packages from here and use no network")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--folder", type=Path,
                        default=Path.home() / ".local/opt/goreecloud/search")
    parser.add_argument("--command", type=Path, default=DEFAULT_COMMAND)
    options = parser.parse_args()
    if any('"' in str(path) or "'" in str(path) or not path.is_absolute()
           for path in (options.folder, options.command)):
        parser.error("--folder and --command need absolute paths without quotation marks")
    os.umask(0o077)
    here = Installation(options.folder, options.command)
    try:
        if options.list:
            for name in here.ready():
                print(f"{name}{'  (in use)' if name == here.active() else ''}")
            return 0
        if options.remove:
            here.remove()
            print("Removed the program. Collections and settings were kept.")
            return 0
        here.check_command()
        name = options.use or here.build(options.revision, options.wheels,
                                         not options.skip_tests)
        before = here.active()
        here.use(name)
        print(f"{options.command} now runs {name}."
              + (f" To go back: --use {before}" if before and before != name else ""))
        if not (Path.home() / ".config/goreecloud/search/settings.toml").exists():
            print("Next, run 'gc-search setup'.")
        for old in here.keep_two():
            print(f"Removed old version {old}.")
    except (Refused, OSError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
