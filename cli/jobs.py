"""Carry out the crawls that programs ask for through the API."""
from __future__ import annotations

import argparse
import contextlib
import signal
import sqlite3
import sys
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from cli.background import (STATE_FOLDER, STOPPED, BusyError, only_one, run_crawl,
                            save_progress)
from cli.units import RESTRICTIONS, UNIT_FOLDER, UnitError, Units
from crawling.job import Outcome
from crawls.queue import READ, Crawl, Queue, QueueError

# Stay a little after the last crawl, so that many small ones need one start.
PATIENCE = 5.0
UNITS = Units("# Written by 'gc-search jobs on'",
              "goreecloud-search-jobs.service", "goreecloud-search-jobs.path")
SERVICE = f"""[Unit]
Description=GoreeCloud Search: crawls that programs asked for

[Service]
ExecStart=%h/.local/bin/gc-search jobs run
TimeoutStopSec=90
IOSchedulingClass=idle
MemoryMax=2G
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
{RESTRICTIONS}"""
PATH = """[Unit]
Description=GoreeCloud Search: wait for crawls that programs ask for

[Path]
PathExists=%h/.local/state/goreecloud/search/crawls.waiting

[Install]
WantedBy=default.target
"""


def _mark() -> Path:
    return Path(STATE_FOLDER).expanduser() / "crawls.on"


def are_on() -> bool:
    """Whether somebody carries them out. A container sees no units, only the mark."""
    if Path(UNIT_FOLDER).expanduser().is_dir():
        return UNITS.are_on()
    return _mark().exists()


def queue() -> Queue:
    return Queue(Path(STATE_FOLDER).expanduser())


def _command(crawl: Crawl) -> list[str]:
    order = crawl.order
    left = order.max_pages - crawl.pages  # Some may be read already.
    return [*order.start, "--into", order.collection, f"--path-prefix={order.path_prefix}",
            f"--max-pages={left}", f"--max-depth={order.max_depth}",
            f"--max-seconds={order.max_seconds}",
            *(["--include-subdomains"] if order.include_subdomains else [])]


def _carry_out(crawls: Queue, crawl: Crawl, stopping: Callable[[], bool]) -> bool:
    """Run one crawl and record how it went. Return whether to go on with others."""
    progress = crawls.progress_file(crawl)
    # Without saved progress it starts again, and so does the count.
    counts = Counter(crawl.outcomes if progress.exists() else {})

    def note(outcome: Outcome) -> None:
        counts[outcome.reason] += 1
        with contextlib.suppress(sqlite3.Error):  # The next page brings another chance.
            crawls.note(crawl, counts)

    def unwanted() -> bool:
        with contextlib.suppress(sqlite3.Error):
            latest = crawls.find(crawl.id)
            return stopping() or latest is None or latest.cancel_requested
        return stopping()

    run = run_crawl(_command(crawl), progress, on_outcome=note, cancelled=unwanted)
    latest = crawls.find(crawl.id)
    if latest is None:
        return True
    pages = sum(counts[name] for name in READ)
    if run.status == STOPPED and pages >= crawl.order.max_pages:
        crawls.end(crawl, "finished", "page_budget", run.message)
    elif run.status == STOPPED and not latest.cancel_requested:
        if run.report is not None:
            save_progress(progress, run.report)
        crawls.release(crawl)
        return False  # The crawl has taken note of the signal, and nobody else.
    elif run.status == STOPPED:
        crawls.end(crawl, "cancelled", "cancelled", run.message)
    elif run.report is None or run.status == 2:
        crawls.end(crawl, "failed", "not_started" if run.report is None else "not_saved",
                   run.message)
    else:
        crawls.end(crawl, "finished" if pages else "failed", run.report["stopped"], run.message)
    return True


def _run(crawls: Queue) -> int:
    asked: list[int] = []
    # The handler only takes a note; see 'gc-search api run'.
    previous = {number: signal.signal(number, lambda number, frame: asked.append(number))
                for number in (signal.SIGINT, signal.SIGTERM)}
    idle_since = time.monotonic()
    try:
        while not asked:
            try:
                with only_one(Path(STATE_FOLDER).expanduser()):
                    crawl = crawls.claim()
                    if crawl is not None:
                        print(f"Crawling into {crawl.order.collection} for {crawl.owner}.",
                              file=sys.stderr, flush=True)
                        if not _carry_out(crawls, crawl, lambda: bool(asked)):
                            break
                        idle_since = time.monotonic()
                        continue
            except BusyError:  # A scheduled update is running, and comes first.
                idle_since = time.monotonic()
            if time.monotonic() - idle_since >= PATIENCE and crawls.is_empty():
                break
            time.sleep(0.5)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
    return 0


def _show(crawls: Queue) -> None:
    print(f"Crawls for programs are {'on' if UNITS.are_on() else 'off'}.")
    for crawl in crawls.latest():
        ending = "" if crawl.reason in (None, "complete", crawl.state) else f" ({crawl.reason})"
        print(f"{crawl.id}  {crawl.state}{ending}  {crawl.pages} pages into "
              f"{crawl.order.collection} for {crawl.owner}, asked {crawl.created_at[:16]}")
        print(f"    {' '.join(crawl.order.start)}")
        if crawl.state == "failed" and crawl.message:
            print(f"    {''.join(c if c.isprintable() else ' ' for c in crawl.message)}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gc-search jobs", description=__doc__,
                                     allow_abbrev=False)
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("on", help="Carry them out in the background, using systemd.")
    commands.add_parser("off", help="Stop, and refuse new ones. Those that wait are kept.")
    commands.add_parser("run", help="Carry out what is waiting, then end.")
    commands.add_parser("cancel", help="Cancel one crawl.").add_argument("id")
    return parser


def main(arguments: list[str]) -> int:
    options = _parser().parse_args(arguments)
    crawls = queue()
    try:
        if options.command == "run":
            return _run(crawls)
        if options.command == "on":
            UNITS.turn_on(SERVICE, PATH)
            _mark().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _mark().touch(0o600)
            print("Programs whose key allows it may now ask for crawls.")
        elif options.command == "off":
            _mark().unlink(missing_ok=True)
            UNITS.turn_off(stop=True)
            print("Crawls for programs are off.")
        elif options.command == "cancel":
            if (crawl := crawls.cancel(options.id)) is None:
                raise QueueError("There is no such crawl.")
            print("It ends after the current page." if crawl.state == "running"
                  else f"It is {crawl.state}.")
        else:
            _show(crawls)
    except (QueueError, UnitError) as error:
        print(error, file=sys.stderr)
        return 2
    except (OSError, sqlite3.Error) as error:
        print(f"This did not work: {error}", file=sys.stderr)
        return 2
    return 0
