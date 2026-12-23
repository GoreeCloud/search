"""Websites that a person chose, kept in the collection with their pages.

A website is a start page and everything below its folder. ``example.org`` and
``www.example.org`` count as the same, because one usually leads to the other.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from crawling.urls import CrawlUrl, parse_url

MAX_WEBSITES = 50
# Made when the first website is added, so older versions can use the file too.
TABLE = """CREATE TABLE IF NOT EXISTS websites(
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, start TEXT NOT NULL,
    prefix TEXT NOT NULL, added_at TEXT NOT NULL) STRICT"""
_DOCUMENTS = (".asp", ".aspx", ".htm", ".html", ".jsp", ".php", ".shtml", ".xhtml")


@dataclass(frozen=True, slots=True)
class Choice:
    """What an address stands for."""
    start: str
    prefix: str

    @property
    def twin(self) -> str:
        """The same start page with ``www.`` added or left out."""
        host = _host(self.start)
        other = host.removeprefix("www.") if host.startswith("www.") else f"www.{host}"
        return self.start.replace(f"//{host}", f"//{other}", 1)

    @property
    def name(self) -> str:
        return _host(self.start).removeprefix("www.") + self.prefix

    def covers(self, url: str) -> bool:
        return (_host(url).removeprefix("www.") == _host(self.start).removeprefix("www.")
                and f"{urlsplit(url).path}/".startswith(self.prefix))


@dataclass(frozen=True, slots=True)
class Website:
    id: int
    choice: Choice
    pages: int
    read_at: str | None


@dataclass(frozen=True, slots=True)
class Saved:
    """One saved page of a website."""
    id: int
    url: str
    title: str
    fetched_at: str


def _host(url: str) -> str:
    return urlsplit(url).hostname or ""


def choose(address: str) -> Choice:
    """Read an address as a person types it, or raise ``UrlRejected``."""
    address = address.strip()
    if address.lower().startswith("http://"):
        address = address[7:]
    if "://" not in address:
        address = f"https://{address}"
    url: CrawlUrl = parse_url(address)
    folder, _, last = url.path.rpartition("/")
    whole = not last or last.lower().endswith(_DOCUMENTS)
    return Choice(url.url, f"{folder}/" if whole else f"{url.path}/")


def describe(rows: Iterable[tuple[int, str, str]], saved: list[Saved]) -> list[Website]:
    """Count the pages of every website."""
    found = []
    for number, start, prefix in rows:
        choice = Choice(start, prefix)
        dates = [page.fetched_at for page in saved if choice.covers(page.url)]
        found.append(Website(number, choice, len(dates), max(dates, default=None)))
    return found
