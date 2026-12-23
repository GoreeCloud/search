"""Collections of documents, each in one SQLite file with its own index.

A collection is one file, so nothing in it can be reached through another
collection. The index is part of the same file and the same transactions: a
document and its index entries appear, change and disappear together. Files
are readable only by their owner, and deleted content is overwritten.
"""
from __future__ import annotations

import os
import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import astuple, dataclass
from datetime import UTC, datetime
from pathlib import Path

from crawling.freshness import Known
from crawling.urls import parse_url
from library.query import to_expression
from library.records import Harvest, Record
from library.websites import MAX_WEBSITES, TABLE, Choice, Saved, Website, describe

APPLICATION_ID = 0x47435331  # "GCS1"
FORMAT_VERSION = 1
MAX_RESULTS = 100
SUFFIX = ".sqlite3"
_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
# A match in the title counts for more than one in the text.
_RELEVANCE = "bm25(terms, 5.0, 1.0)"

_FORMAT = f"""
BEGIN;
CREATE TABLE documents(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    engine TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    stored_at TEXT NOT NULL
) STRICT;
CREATE VIRTUAL TABLE terms USING fts5(
    title, text, content='documents', content_rowid='id',
    tokenize='porter unicode61 remove_diacritics 2');
CREATE TRIGGER document_added AFTER INSERT ON documents BEGIN
    INSERT INTO terms(rowid, title, text) VALUES(new.id, new.title, new.text);
END;
CREATE TRIGGER document_removed AFTER DELETE ON documents BEGIN
    INSERT INTO terms(terms, rowid, title, text)
        VALUES('delete', old.id, old.title, old.text);
END;
CREATE TRIGGER document_changed AFTER UPDATE OF title, text ON documents BEGIN
    INSERT INTO terms(terms, rowid, title, text)
        VALUES('delete', old.id, old.title, old.text);
    INSERT INTO terms(rowid, title, text) VALUES(new.id, new.title, new.text);
END;
PRAGMA application_id = {APPLICATION_ID};
PRAGMA user_version = {FORMAT_VERSION};
COMMIT;
"""

# Made when pages are first added, so the format stays readable by versions that
# do not know this table. The triggers keep it right when such a version writes.
_KNOWN = (
    """CREATE TABLE IF NOT EXISTS known(
        id INTEGER PRIMARY KEY, etag TEXT NOT NULL, modified TEXT NOT NULL,
        links TEXT NOT NULL) STRICT""",
    """CREATE TRIGGER IF NOT EXISTS known_removed AFTER DELETE ON documents BEGIN
        DELETE FROM known WHERE id = old.id; END""",
    """CREATE TRIGGER IF NOT EXISTS known_outdated AFTER UPDATE OF sha256 ON documents
        BEGIN DELETE FROM known WHERE id = old.id; END""",
)


class LibraryError(Exception):
    """The library cannot do this; the message is meant for the person."""


@dataclass(frozen=True, slots=True)
class Hit:
    id: int
    url: str
    title: str
    excerpt: str
    fetched_at: str


@dataclass(frozen=True, slots=True)
class Results:
    total: int
    hits: tuple[Hit, ...]


@dataclass(slots=True)
class Changes:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    outdated: int = 0
    withdrawn: int = 0


class Collection:
    """One open collection. Use it as a context manager or close it."""

    def __init__(self, path: Path, *, read_seconds: float | None = None) -> None:
        """Open a file. With ``read_seconds`` it is only read, and only that long."""
        only_read = read_seconds is not None
        self._db = sqlite3.connect(
            f"{path.absolute().as_uri()}?mode={'ro' if only_read else 'rw'}", uri=True,
            isolation_level=None, timeout=read_seconds if only_read else 10)
        if only_read:
            deadline = time.monotonic() + read_seconds
            self._db.set_progress_handler(lambda: time.monotonic() > deadline, 1_000)
        try:
            self._db.executescript("PRAGMA trusted_schema = OFF;"
                                   "PRAGMA cell_size_check = ON;"
                                   "PRAGMA secure_delete = ON;")
            if (self._value("PRAGMA application_id"),
                    self._value("PRAGMA user_version")) == (0, 0):
                self._db.executescript(_FORMAT)
            if self._value("PRAGMA application_id") != APPLICATION_ID:
                raise LibraryError("This file is not a collection.")
            if self._value("PRAGMA user_version") != FORMAT_VERSION:
                raise LibraryError("This collection needs another version of Search.")
        except sqlite3.DatabaseError:
            self._db.close()
            raise LibraryError("This collection cannot be read.") from None
        except LibraryError:
            self._db.close()
            raise

    def __enter__(self) -> Collection:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._db.close()

    def _value(self, statement: str, *values: object) -> int:
        return self._db.execute(statement, values).fetchone()[0]

    def __len__(self) -> int:
        return self._value("SELECT count(*) FROM documents")

    def add(self, harvest: Harvest) -> Changes:
        """Apply a whole harvest or none of it. Older pages never replace newer."""
        changes = Changes()
        stored_at = datetime.now(UTC).isoformat(timespec="seconds")
        self._db.execute("BEGIN IMMEDIATE")
        with self._db:
            for statement in _KNOWN:
                self._db.execute(statement)
            for record in harvest.records:
                name = self._add(record, stored_at)
                setattr(changes, name, getattr(changes, name) + 1)
                if name != "outdated":
                    self._remember(record.url, harvest.known.get(record.url))
            for url, sha256, checked_at in harvest.confirmed:
                changes.unchanged += self._db.execute(
                    "UPDATE documents SET fetched_at = ? WHERE url = ? AND sha256 = ?"
                    " AND fetched_at <= ?", (checked_at, url, sha256, checked_at)).rowcount
            for url in harvest.withdrawn:
                changes.withdrawn += self._db.execute(
                    "DELETE FROM documents WHERE url = ? AND fetched_at <= ?",
                    (url, harvest.as_of)).rowcount
            if changes.updated or changes.withdrawn:
                self._forget_removed_words()
        return changes

    def _add(self, record: Record, stored_at: str) -> str:
        known = self._db.execute(
            "SELECT id, title, sha256, text, fetched_at FROM documents WHERE url = ?",
            (record.url,)).fetchone()
        if known is None:
            self._db.execute(
                "INSERT INTO documents(url, title, text, sha256, engine, fetched_at,"
                " stored_at) VALUES(?, ?, ?, ?, ?, ?, ?)", (*astuple(record), stored_at))
            return "added"
        number, title, sha256, text, fetched_at = known
        if record.fetched_at < fetched_at:
            return "outdated"
        if (record.title, record.sha256, record.text) == (title, sha256, text):
            self._db.execute("UPDATE documents SET fetched_at = ? WHERE id = ?",
                             (record.fetched_at, number))
            return "unchanged"
        self._db.execute(
            "UPDATE documents SET title = ?, text = ?, sha256 = ?, engine = ?,"
            " fetched_at = ?, stored_at = ? WHERE id = ?",
            (record.title, record.text, record.sha256, record.engine,
             record.fetched_at, stored_at, number))
        return "updated"

    def _remember(self, url: str, known: Known | None) -> None:
        self._db.execute("DELETE FROM known WHERE id ="
                         " (SELECT id FROM documents WHERE url = ?)", (url,))
        if known is not None:
            self._db.execute(
                "INSERT INTO known SELECT id, ?, ?, ? FROM documents WHERE url = ?",
                (known.etag, known.modified, "\n".join(known.links), url))

    def known(self, url: str, engine: str) -> Known | None:
        """Return how to ask whether a page changed since it was kept.

        A page read by another extraction engine is not known, so that it is
        read again. Nothing here is ever a reason to stop a crawl.
        """
        try:
            row = self._db.execute(
                "SELECT sha256, etag, modified, links FROM documents JOIN known USING(id)"
                " WHERE url = ? AND engine = ?", (url, engine)).fetchone()
            if row is None:
                return None
            links = tuple(row[3].split("\n")) if row[3] else ()
            if any(parse_url(link).url != link for link in links):
                return None
        except (sqlite3.Error, ValueError):
            return None
        return Known(*row[:3], links)

    def get(self, number: int) -> Record | None:
        row = self._db.execute(
            "SELECT url, title, text, sha256, engine, fetched_at FROM documents"
            " WHERE id = ?", (number,)).fetchone()
        return Record(*row) if row else None

    def delete(self, number: int) -> bool:
        """Remove a document and its index entries for good."""
        self._db.execute("BEGIN IMMEDIATE")
        with self._db:
            found = self._db.execute("DELETE FROM documents WHERE id = ?",
                                     (number,)).rowcount == 1
            if found:
                self._forget_removed_words()
        return found

    def websites(self) -> list[Website]:
        """Return the chosen websites by name, with what is saved of them."""
        if not self._value("SELECT count(*) FROM sqlite_schema WHERE name = 'websites'"):
            return []
        return describe(self._db.execute("SELECT id, start, prefix FROM websites ORDER BY name"),
                        self._saved())

    def _saved(self) -> list[Saved]:
        return [Saved(*row) for row in self._db.execute(
            "SELECT id, url, title, fetched_at FROM documents ORDER BY url")]

    def add_website(self, choice: Choice) -> Website:
        """Choose a website. The same one with another start page is replaced."""
        self._db.execute("BEGIN IMMEDIATE")
        with self._db:
            self._db.execute(TABLE)
            self._db.execute(
                "INSERT INTO websites(name, start, prefix, added_at) VALUES(?, ?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET start = excluded.start",
                (choice.name, choice.start, choice.prefix,
                 datetime.now(UTC).isoformat(timespec="seconds")))
            if self._value("SELECT count(*) FROM websites") > MAX_WEBSITES:
                raise LibraryError(f"There can be {MAX_WEBSITES} websites. Remove one first.")
        return next(site for site in self.websites() if site.choice.name == choice.name)

    def pages_of(self, website: Website) -> list[Saved]:
        return [page for page in self._saved() if website.choice.covers(page.url)]

    def remove_website(self, website: Website) -> None:
        """Forget a website and its pages, except those of another one."""
        others = [site.choice for site in self.websites() if site.id != website.id]
        self._db.execute("BEGIN IMMEDIATE")
        with self._db:
            self._db.execute("DELETE FROM websites WHERE id = ?", (website.id,))
            self._db.executemany(
                "DELETE FROM documents WHERE id = ?",
                [(page.id,) for page in self.pages_of(website)
                 if not any(other.covers(page.url) for other in others)])
            self._forget_removed_words()

    def _forget_removed_words(self) -> None:
        """Merge the index, which otherwise keeps removed words on disk.

        FTS5 also has a 'secure-delete' setting. It is not used, because it leaves
        small indexes inconsistent in SQLite 3.45.
        """
        self._db.execute("INSERT INTO terms(terms) VALUES('optimize')")

    def search(self, query: str, *, limit: int = 10, offset: int = 0) -> Results:
        """Return the most relevant documents; equal relevance keeps their order."""
        if not 0 < limit <= MAX_RESULTS or offset < 0:
            raise ValueError("limit or offset is out of range")
        expression = to_expression(query)
        self._db.execute("BEGIN")
        with self._db:
            total = self._value("SELECT count(*) FROM terms WHERE terms MATCH ?",
                                expression)
            found = self._db.execute(
                f"SELECT rowid, {_RELEVANCE} AS relevance FROM terms"
                " WHERE terms MATCH ? ORDER BY relevance, rowid LIMIT ? OFFSET ?",
                (expression, limit, offset)).fetchall()
            hits = tuple(self._hit(expression, number) for number, _ in found)
        return Results(total, hits)

    def _hit(self, expression: str, number: int) -> Hit:
        return Hit(number, *self._db.execute(
            "SELECT url, documents.title, snippet(terms, 1, '', '', '…', 30), fetched_at"
            " FROM terms JOIN documents ON documents.id = terms.rowid"
            " WHERE terms MATCH ? AND terms.rowid = ?", (expression, number)).fetchone())

    def rebuild(self) -> None:
        """Make the index again from the stored documents alone."""
        self._db.execute("INSERT INTO terms(terms) VALUES('rebuild')")

    def verify(self) -> None:
        """Check the file, and the index against the documents, or raise."""
        try:
            if self._db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise LibraryError("The collection file is damaged.")
            self._db.execute("INSERT INTO terms(terms, rank) VALUES('integrity-check', 1)")
        except sqlite3.DatabaseError:
            raise LibraryError("The index does not match the documents.") from None

    def backup(self, target: Path) -> None:
        """Write a consistent copy to a new private file."""
        _create_private(target)
        with closing(sqlite3.connect(target)) as copy:
            self._db.backup(copy)


def _create_private(path: Path) -> None:
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))


class Library:
    """A private folder of collections."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _path(self, name: str) -> Path:
        if not _NAME.fullmatch(name):
            raise LibraryError("A collection name uses a-z, 0-9 and inner hyphens.")
        path = self._folder / f"{name}{SUFFIX}"
        if path.is_symlink():
            raise LibraryError("A collection cannot be a link.")
        return path

    def exists(self, name: str) -> bool:
        """Say whether there is such a collection, or raise for an unusable name."""
        return self._path(name).exists()

    def names(self) -> Iterator[str]:
        for path in sorted(self._folder.glob(f"*{SUFFIX}")):
            if _NAME.fullmatch(path.name.removesuffix(SUFFIX)) and not path.is_symlink():
                yield path.name.removesuffix(SUFFIX)

    def open(self, name: str, *, create: bool = False,
             read_seconds: float | None = None) -> Collection:
        path = self._path(name)
        if not path.exists():
            if not create:
                raise LibraryError(f"There is no collection named {name}.")
            self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            _create_private(path)
        return Collection(path, read_seconds=read_seconds)

    def remove(self, name: str) -> None:
        """Delete a whole collection."""
        path = self._path(name)
        if not path.exists():
            raise LibraryError(f"There is no collection named {name}.")
        path.unlink()
