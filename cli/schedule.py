"""Keep chosen collections up to date.

Nothing is ever updated unless you added it here. A schedule entry is a crawl
command with an interval. A run that reaches its limits goes on where it
stopped the next time; a finished one starts again and asks only for changes.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cli import crawl
from cli.settings import SettingsError, read_settings
from crawling.resume import continuation
from library.records import load_report
from library.store import Library, LibraryError

SCHEDULE_FILE = "~/.config/goreecloud/search/schedule.json"
STATE_FOLDER = "~/.local/state/goreecloud/search"
UNIT_FOLDER = "~/.config/systemd/user"
COMMAND = "~/.local/bin/gc-search"
UNIT = "goreecloud-search-update"
MARK = "# Written by 'gc-search schedule on'"
SCHEMA = "goreecloud.search.schedule/1"
BUSY, STOPPED = 75, 130
RETRY = timedelta(hours=6)
SLACK = timedelta(minutes=10)  # A timer never fires at exactly the same moment.
_INTERVAL = re.compile(r"([1-9][0-9]{0,3})([hd])")
# The schedule sets these itself, or they make no sense when repeated.
_RESERVED = frozenset({"--into", "--output", "--resume", "--plan", "--refetch", "--help", "-h"})
SERVICE = f"""{MARK}
[Unit]
Description=GoreeCloud Search: update the scheduled collections

[Service]
Type=oneshot
ExecStart=%h/.local/bin/gc-search update
# Another update was running, or this one was asked to stop.
SuccessExitStatus={BUSY} {STOPPED}
TimeoutStopSec=90
Nice=10
IOSchedulingClass=idle
UMask=0077
MemoryMax=2G
NoNewPrivileges=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
SystemCallArchitectures=native
"""
TIMER = f"""{MARK}
[Unit]
Description=GoreeCloud Search: look for scheduled updates every hour

[Timer]
OnCalendar=*-*-* *:07:00
RandomizedDelaySec=5min
Persistent=true

[Install]
WantedBy=timers.target
"""


class ScheduleError(Exception):
    """The schedule cannot do this; the message is meant for the person."""


def _now() -> datetime:
    return datetime.now(UTC)


def _interval(value: str) -> int:
    """Return hours for text such as ``6h`` or ``7d``."""
    match = _INTERVAL.fullmatch(value)
    hours = int(match[1]) * (24 if match[2] == "d" else 1) if match else 0
    if not 1 <= hours <= 90 * 24:
        raise argparse.ArgumentTypeError("use hours or days, from 1h to 90d")
    return hours


def _write(path: Path, content: Any) -> None:
    """Replace a private JSON file in one step."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", delete=False) as file:
        try:
            json.dump(content, file, ensure_ascii=False, indent=1)
            file.close()
            os.replace(file.name, path)
        except BaseException:
            os.unlink(file.name)
            raise


def _read(path: Path) -> dict[str, Any]:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema": SCHEMA, "collections": {}}
    except (OSError, ValueError, RecursionError) as error:
        raise ScheduleError(f"{path} cannot be read: {error}") from None
    if (type(content) is not dict or content.get("schema") != SCHEMA
            or type(content.get("collections")) is not dict):
        raise ScheduleError(f"{path} has another format.")
    return content


class Schedule:
    """The chosen collections, and how their latest updates went."""

    def __init__(self) -> None:
        self._file = Path(SCHEDULE_FILE).expanduser()
        self._folder = Path(STATE_FOLDER).expanduser()
        self._results_file = self._folder / "updates.json"
        self.entries: dict[str, Any] = _read(self._file)["collections"]
        self.results: dict[str, Any] = _read(self._results_file)["collections"]

    def _save(self) -> None:
        _write(self._file, {"schema": SCHEMA, "collections": self.entries})

    def _save_results(self) -> None:
        _write(self._results_file, {"schema": SCHEMA, "collections": self.results})

    def progress_file(self, name: str) -> Path:
        return self._folder / f"{name}.progress.json"

    def _forget(self, name: str) -> None:
        self.progress_file(name).unlink(missing_ok=True)
        if self.results.pop(name, None) is not None:
            self._save_results()

    def add(self, name: str, every: int, arguments: list[str]) -> None:
        self._forget(name)
        self.entries[name] = {"every_hours": every, "arguments": arguments,
                              "added_at": _now().isoformat(timespec="seconds")}
        self._save()

    def remove(self, name: str) -> None:
        if name not in self.entries:
            raise ScheduleError(f"{name} is not in the schedule.")
        del self.entries[name]
        self._save()
        self._forget(name)

    def next_update(self, name: str) -> datetime | None:
        """Return when the next update is due, or ``None`` for at once."""
        if (last := self.results.get(name)) is None:
            return None
        wait = timedelta(hours=self.entries[name]["every_hours"])
        if last["result"] == "failed":
            wait = min(wait, RETRY)
        return datetime.fromisoformat(last["at"]) + wait

    def is_due(self, name: str) -> bool:
        due = self.next_update(name)
        return due is None or _now() >= due - SLACK

    def problem(self, name: str) -> str | None:
        """Say what is wrong with the updates of a collection, if anything."""
        last = self.results.get(name)
        if last is not None and last["result"] == "failed":
            return f"failed: {last['message']}"
        due = self.next_update(name) or datetime.fromisoformat(self.entries[name]["added_at"])
        wait = timedelta(hours=max(3, self.entries[name]["every_hours"]))
        return "late: updates are not running" if _now() > due + wait else None

    @contextlib.contextmanager
    def lock(self):
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self._folder / "updates.lock").open("a") as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise BusyError("Another update is running.") from None
            yield

    def update(self, name: str) -> int:
        """Crawl one collection and record how it went."""
        progress = self.progress_file(name)
        command = [*self.entries[name]["arguments"], "--into", name]
        resumed = False
        # Without usable progress it starts again rather than fail for ever.
        with contextlib.suppress(OSError, ValueError):
            continuation(load_report(progress))
            command += ["--resume", str(progress)]
            resumed = True
        reports: list[dict[str, Any]] = []
        echo = _Echo(sys.stderr)
        with contextlib.redirect_stderr(echo):
            try:
                status = crawl.main(command, prog="gc-search crawl",
                                    on_report=reports.append)
            except SystemExit as error:
                status = error.code
            except Exception:  # noqa: BLE001 - one defect must not stop the others
                traceback.print_exc()
                status = 2
        report = reports[0] if reports else None
        finished = report is not None and report["stopped"] == "complete"
        if status == 1 and resumed and finished:
            status = 0  # What was left could not be read; a new round comes next.
        if report is not None and status != 2:
            if finished:
                progress.unlink(missing_ok=True)
            else:
                _write(progress, _without_text(report))
        result = {0: "updated", STOPPED: "stopped"}.get(status, "failed")
        self.results[name] = {"at": _now().isoformat(timespec="seconds"), "result": result,
                              "finished": finished, "message": echo.last[:300]}
        self._save_results()
        return status


class BusyError(ScheduleError):
    """Another update holds the lock."""


class _Echo(io.TextIOBase):
    """Pass messages on and remember the last line."""

    def __init__(self, target: Any) -> None:
        self._target = target
        self.last = ""

    def write(self, text: str) -> int:
        self.last = next((line.strip() for line in reversed(text.splitlines())
                          if line.strip()), self.last)
        return self._target.write(text)

    def flush(self) -> None:
        self._target.flush()


def _without_text(report: dict[str, Any]) -> dict[str, Any]:
    """Keep addresses and hashes only: page text belongs in the collection."""
    kept = ("url", "requested_url", "sha256")
    return {**report, "pages": [{name: page[name] for name in kept}
                                for page in report["pages"]]}


def _systemctl(*arguments: str) -> str:
    done = subprocess.run(["systemctl", "--user", *arguments], check=False, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode:
        raise ScheduleError(f"systemctl {arguments[0]} failed: {done.stdout.strip()}")
    return done.stdout


def _units() -> dict[Path, str]:
    folder = Path(UNIT_FOLDER).expanduser()
    return {folder / f"{UNIT}.service": SERVICE, folder / f"{UNIT}.timer": TIMER}


def _check_units() -> None:
    for path in _units():
        if path.is_symlink() or path.exists() and not path.read_text().startswith(MARK):
            raise ScheduleError(f"{path} belongs to something else.")


def is_on() -> bool:
    return all(path.exists() for path in _units())


def turn_on() -> None:
    if not os.access(Path(COMMAND).expanduser(), os.X_OK):
        raise ScheduleError("Install Search first; see docs/INSTALL.md.")
    _check_units()
    for path, content in _units().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    _systemctl("daemon-reload")
    _systemctl("enable", "--now", f"{UNIT}.timer")


def turn_off() -> None:
    _check_units()
    if is_on():
        _systemctl("disable", "--now", f"{UNIT}.timer")
    for path in _units():
        path.unlink(missing_ok=True)
    _systemctl("daemon-reload")


def _color(text: str, code: int) -> str:
    plain = not sys.stdout.isatty() or "NO_COLOR" in os.environ
    return text if plain else f"\x1b[{code}m{text}\x1b[0m"


def _local(moment: datetime) -> str:
    return f"{moment.astimezone():%Y-%m-%d %H:%M}"


def _every(hours: int) -> str:
    return f"{hours // 24}d" if hours % 24 == 0 else f"{hours}h"


def _show(schedule: Schedule) -> int:
    """List the schedule. The exit status is 1 if anything needs attention."""
    troubled = False
    for name, entry in sorted(schedule.entries.items()):
        print(f"{name}  every {_every(entry['every_hours'])}  {shlex.join(entry['arguments'])}")
        last, due = schedule.results.get(name), schedule.next_update(name)
        if last is not None:
            more = "" if last["finished"] else "; more pages follow next time"
            text = (_color("failed", 31) if last["result"] == "failed"
                    else _color(last["result"], 32) + more)
            print(f"    Last update {_local(datetime.fromisoformat(last['at']))}: {text}")
        if problem := schedule.problem(name):
            troubled = True
            print(f"    {_color('Needs attention', 33)}, {problem}")
        print(f"    Next update: {'at the next opportunity' if due is None else _local(due)}")
    if not schedule.entries:
        print("Nothing is scheduled.")
    print(f"Automatic updates are {'on' if is_on() else 'off'}.")
    return 1 if troubled else 0


def warn() -> None:
    """Point out failed or missing updates, without ever getting in the way."""
    with contextlib.suppress(Exception):
        schedule = Schedule()
        names = [name for name in schedule.entries if schedule.problem(name)]
        if names:
            print(f"Updates need attention: {', '.join(sorted(names))}."
                  " See 'gc-search schedule'.", file=sys.stderr)


def _plan(name: str, arguments: list[str]) -> None:
    """Refuse an entry that could never run, and show what it will do."""
    for argument in arguments:
        if argument.partition("=")[0] in _RESERVED:
            raise ScheduleError(f"{argument} cannot be used in a schedule.")
    if not arguments:
        raise ScheduleError("Name a page to start from.")
    Library(Path(read_settings().collections).expanduser()).exists(name)
    try:
        status = crawl.main([*arguments, "--plan"], prog="gc-search schedule add")
    except SystemExit as error:
        status = error.code
    if status:
        raise ScheduleError("Nothing was scheduled.")


def _schedule(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="gc-search schedule", description=__doc__, allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command")
    add = commands.add_parser(
        "add", allow_abbrev=False, help="Add or replace the updates of a collection.",
        usage="gc-search schedule add COLLECTION URL [URL ...] [--every 1d] [crawl options]",
        epilog="Scope and limits are the options of 'gc-search crawl'; see its --help.")
    add.add_argument("collection")
    add.add_argument("--every", type=_interval, default=24, metavar="INTERVAL",
                     help="for example 6h, 1d or 7d (default: 1d)")
    remove = commands.add_parser("remove", help="Stop updating a collection; its pages stay.")
    remove.add_argument("collection")
    commands.add_parser("on", help="Update automatically, using a systemd user timer.")
    commands.add_parser("off", help="Update only when asked.")
    options, rest = parser.parse_known_args(arguments)
    if options.command != "add" and rest:
        parser.error(f"unknown argument: {rest[0]}")
    if options.command == "add":
        _plan(options.collection, rest)
        with Schedule().lock():
            Schedule().add(options.collection, options.every, rest)
        print(f"{options.collection} will be updated every {_every(options.every)}.")
        if not is_on():
            print("Automatic updates are off. Turn them on with 'gc-search schedule on'.")
    elif options.command == "remove":
        with Schedule().lock():
            Schedule().remove(options.collection)
        print(f"{options.collection} is no longer updated. Its pages are kept.")
    elif options.command == "on":
        turn_on()
        print("Automatic updates are on. They run while you are signed in, or always if"
              " 'loginctl enable-linger' is set for you.")
    elif options.command == "off":
        turn_off()
        print("Automatic updates are off.")
    else:
        return _show(Schedule())
    return 0


def _update(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="gc-search update",
        description="Update the scheduled collections that are due, or the ones named here.")
    parser.add_argument("collections", nargs="*", metavar="COLLECTION")
    names = parser.parse_args(arguments).collections
    with Schedule().lock():
        schedule = Schedule()  # Read again now that nobody else can change it.
        if unknown := [name for name in names if name not in schedule.entries]:
            raise ScheduleError(f"{unknown[0]} is not in the schedule.")
        due = names or [name for name in sorted(schedule.entries) if schedule.is_due(name)]
        failed = False
        for name in due:
            print(f"Updating {name}.", file=sys.stderr, flush=True)
            status = schedule.update(name)
            if status == STOPPED:
                return STOPPED
            failed = failed or status != 0
    if not due:
        print("No update is due.", file=sys.stderr)
    return 1 if failed else 0


def main(command: str, arguments: list[str]) -> int:
    run: Callable[[list[str]], int] = {"schedule": _schedule, "update": _update}[command]
    try:
        return run(arguments)
    except BusyError as error:
        print(error, file=sys.stderr)
        return BUSY
    except (ScheduleError, LibraryError, SettingsError, OSError) as error:
        print(error, file=sys.stderr)
        return 2
