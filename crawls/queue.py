"""A private queue between the programs that ask for crawls and the crawler.

The service that listens only writes requests here. The crawler takes them one
at a time. A marker file exists while something may be waiting, so that systemd
can start the crawler; the queue itself is the only record of what is waiting.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from crawling.job import CrawlLimits, CrawlScope
from crawling.urls import UrlRejected, parse_url

FORMAT_VERSION = 1
MAX_START = 20
MAX_ATTEMPTS = 3
MAX_LISTED = 100
# Crawls of one program that have not ended, and how long the others are kept.
MAX_OPEN = 10
KEPT = timedelta(days=30)
RANGES = {"max_pages": (1, 500), "max_depth": (0, 10), "max_seconds": (10, 3600)}
_COLLECTION = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
READ = ("extracted", "unchanged")
_FORMAT = f"""CREATE TABLE crawls(
    number INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, owner TEXT NOT NULL,
    request TEXT NOT NULL, state TEXT NOT NULL, cancel INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0, outcomes TEXT NOT NULL DEFAULT '{{}}',
    reason TEXT, message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, started_at TEXT, ended_at TEXT) STRICT;
PRAGMA user_version = {FORMAT_VERSION};"""


class QueueError(Exception):
    """The queue cannot do this; the message is meant for the person."""


class TooMany(QueueError):
    """The program has too many crawls that have not ended."""


@dataclass(frozen=True, slots=True)
class Order:
    """What to crawl. Making one checks everything that needs no network."""
    collection: str
    start: tuple[str, ...]
    path_prefix: str = "/"
    include_subdomains: bool = False
    max_pages: int = 20
    max_depth: int = 2
    max_seconds: int = 300

    def __post_init__(self) -> None:
        if not _COLLECTION.fullmatch(self.collection):
            raise ValueError("A collection name uses a-z, 0-9 and inner hyphens.")
        if not 1 <= len(self.start) <= MAX_START:
            raise ValueError(f"Name 1 to {MAX_START} start pages.")
        for name, (low, high) in RANGES.items():
            if not low <= getattr(self, name) <= high:
                raise ValueError(f"{name} must be a whole number from {low} to {high}.")
        CrawlLimits(max_pages=self.max_pages, max_depth=self.max_depth,
                    max_seconds=self.max_seconds)
        for number, page in enumerate(self.start, 1):
            try:
                url = parse_url(page)
            except UrlRejected as error:
                raise ValueError(f"Start page {number} is not accepted: {error.reason}.") from None
            scope = CrawlScope(frozenset({url.host}), path_prefix=self.path_prefix)
            if reason := scope.rejection(url):
                raise ValueError(f"Start page {number} is not accepted: {reason}.")


@dataclass(frozen=True, slots=True)
class Crawl:
    id: str
    owner: str
    order: Order
    state: str
    cancel_requested: bool
    outcomes: dict[str, int]
    reason: str | None
    message: str
    created_at: str
    started_at: str | None
    ended_at: str | None

    @property
    def pages(self) -> int:
        return sum(self.outcomes.get(name, 0) for name in READ)


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp() -> str:
    return _now().isoformat(timespec="seconds")


def _crawl(row: sqlite3.Row) -> Crawl:
    request = json.loads(row["request"])
    return Crawl(row["id"], row["owner"], Order(**{**request, "start": tuple(request["start"])}),
                 row["state"], bool(row["cancel"]), json.loads(row["outcomes"]), row["reason"],
                 row["message"], row["created_at"], row["started_at"], row["ended_at"])


class Queue:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._file = folder / "crawls.sqlite3"
        self.marker = folder / "crawls.waiting"

    def progress_file(self, crawl: Crawl) -> Path:
        return self._folder / f"crawl-{crawl.id}.resume.json"

    @contextmanager
    def _changes(self) -> Iterator[sqlite3.Connection]:
        """Open the queue for one transaction."""
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(self._file, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600))
        with closing(sqlite3.connect(self._file, timeout=5, isolation_level=None)) as database:
            database.row_factory = sqlite3.Row
            database.execute("PRAGMA secure_delete = ON")
            database.execute("BEGIN IMMEDIATE")
            version = database.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in _FORMAT.split(";\n"):
                    database.execute(statement)
            elif version != FORMAT_VERSION:
                raise QueueError(f"{self._file} has another format.")
            yield database  # Without the commit, closing takes everything back.
            database.execute("COMMIT")

    def _announce(self) -> None:
        self.marker.touch(mode=0o600)

    def add(self, owner: str, order: Order) -> Crawl:
        with self._changes() as database:
            old = (_now() - KEPT).isoformat(timespec="seconds")
            database.execute("DELETE FROM crawls WHERE ended_at < ?", (old,))
            waiting = database.execute("SELECT count(*) FROM crawls WHERE owner = ?"
                                       " AND ended_at IS NULL", (owner,)).fetchone()[0]
            if waiting >= MAX_OPEN:
                raise TooMany(f"{MAX_OPEN} crawls have not ended yet.")
            row = database.execute(
                "INSERT INTO crawls(id, owner, request, state, created_at)"
                " VALUES(?, ?, ?, 'waiting', ?) RETURNING *",
                (secrets.token_hex(16), owner, json.dumps(asdict(order)), _stamp())).fetchone()
            crawl = _crawl(row)
        self._announce()
        return crawl

    def latest(self, owner: str | None = None) -> list[Crawl]:
        """Return the newest crawls, of one program or of all."""
        with self._changes() as database:
            rows = database.execute(
                "SELECT * FROM crawls WHERE owner = ? OR ? IS NULL ORDER BY number DESC LIMIT ?",
                (owner, owner, MAX_LISTED)).fetchall()
        return [_crawl(row) for row in rows]

    def find(self, identifier: str, owner: str | None = None) -> Crawl | None:
        with self._changes() as database:
            row = database.execute("SELECT * FROM crawls WHERE id = ? AND (owner = ? OR ? IS NULL)",
                                   (identifier, owner, owner)).fetchone()
        return None if row is None else _crawl(row)

    def cancel(self, identifier: str, owner: str | None = None) -> Crawl | None:
        """Cancel a waiting crawl, or ask a running one to end."""
        with self._changes() as database:
            self._cancel(database, "id = ? AND (owner = ? OR ? IS NULL)",
                         (identifier, owner, owner))
        return self.find(identifier, owner)

    def cancel_all(self, owner: str) -> None:
        with self._changes() as database:
            self._cancel(database, "owner = ?", (owner,))

    @staticmethod
    def _cancel(database: sqlite3.Connection, which: str, values: tuple[Any, ...]) -> None:
        database.execute(f"UPDATE crawls SET cancel = 1 WHERE state = 'running' AND {which}",
                         values)
        database.execute("UPDATE crawls SET cancel = 1, state = 'cancelled', reason = 'cancelled',"
                         f" ended_at = ? WHERE state = 'waiting' AND {which}", (_stamp(), *values))

    def forget(self, crawls: list[Crawl]) -> None:
        """Delete what is known about crawls that have ended."""
        with self._changes() as database:
            database.executemany("DELETE FROM crawls WHERE id = ? AND ended_at IS NOT NULL",
                                 [(crawl.id,) for crawl in crawls])

    # What follows is for the crawler, which holds the lock of background crawls.

    def claim(self) -> Crawl | None:
        """Take the oldest waiting crawl.

        Only one crawler runs at a time, so a crawl that still counts as running
        belongs to one that was killed. It is tried again, but not for ever.
        """
        with self._changes() as database:
            end = "UPDATE crawls SET state = ?, reason = ?, ended_at = ? WHERE state = 'running'"
            database.execute(f"{end} AND cancel = 1", ("cancelled", "cancelled", _stamp()))
            database.execute(f"{end} AND attempts >= ?",
                             ("failed", "interrupted", _stamp(), MAX_ATTEMPTS))
            database.execute("UPDATE crawls SET state = 'waiting' WHERE state = 'running'")
            row = database.execute(
                "UPDATE crawls SET state = 'running', attempts = attempts + 1,"
                " started_at = coalesce(started_at, ?) WHERE number ="
                " (SELECT min(number) FROM crawls WHERE state = 'waiting') RETURNING *",
                (_stamp(),)).fetchone()
        return None if row is None else _crawl(row)

    def is_empty(self) -> bool:
        """Take the marker away, unless something came in meanwhile."""
        self.marker.unlink(missing_ok=True)
        with self._changes() as database:
            waits = database.execute("SELECT 1 FROM crawls WHERE ended_at IS NULL").fetchone()
            if not waits:  # Whatever was saved to go on from is of no more use.
                for path in self._folder.glob("crawl-*.resume.json"):
                    path.unlink(missing_ok=True)
        if waits:
            self._announce()
        return waits is None

    def note(self, crawl: Crawl, outcomes: dict[str, int]) -> None:
        with self._changes() as database:
            database.execute("UPDATE crawls SET outcomes = ? WHERE id = ?",
                             (json.dumps(outcomes), crawl.id))

    def release(self, crawl: Crawl) -> None:
        """Give a crawl back that was interrupted in good order."""
        with self._changes() as database:
            database.execute("UPDATE crawls SET state = 'waiting', attempts = attempts - 1"
                             " WHERE id = ?", (crawl.id,))
        self._announce()

    def end(self, crawl: Crawl, state: str, reason: str, message: str) -> None:
        with self._changes() as database:
            database.execute("UPDATE crawls SET state = ?, reason = ?, message = ?, ended_at = ?"
                             " WHERE id = ?", (state, reason, message, _stamp(), crawl.id))
