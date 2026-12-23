"""Let a person choose websites to keep. The crawler behind the queue visits them."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from crawling.urls import UrlRejected
from crawls.queue import Crawl, Order, Queue, TooMany
from federation.search import READ_SECONDS
from library.store import Library, LibraryError
from library.websites import Saved, Website, choose

MAX_PAGES, MAX_DEPTH, MAX_SECONDS = 100, 3, 900


class Refusal(Exception):
    """The person gets this message instead."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True, slots=True)
class Shown:
    """A website and its latest crawl, if that is still known."""
    website: Website
    crawl: Crawl | None

    @property
    def is_busy(self) -> bool:
        return self.crawl is not None and self.crawl.ended_at is None


class Websites:
    """The websites of one collection. Everybody who shares it sees the same."""

    def __init__(self, library: Library, crawls: Queue, crawls_are_on: Callable[[], bool],
                 collection: str) -> None:
        self._library = library
        self._crawls = crawls
        self._crawls_are_on = crawls_are_on
        self._collection = collection
        self._owner = owner(collection)

    @property
    def can_read(self) -> bool:
        """Say whether anything would visit a website now."""
        return self._crawls_are_on()

    def all(self) -> list[Shown]:
        if not self._library.exists(self._collection):
            return []
        with self._library.open(self._collection, read_seconds=READ_SECONDS) as collection:
            websites = collection.websites()
        latest: dict[str, Crawl] = {}
        for crawl in self._crawls.latest(self._owner):
            latest.setdefault(crawl.order.start[0], crawl)
        return [Shown(website, latest.get(website.choice.start)) for website in websites]

    def find(self, number: str) -> Shown:
        for shown in self.all():
            if str(shown.website.id) == number:
                return shown
        raise Refusal(404, "This website is not in your list any more.")

    def saved(self, website: Website) -> list[Saved]:
        with self._library.open(self._collection, read_seconds=READ_SECONDS) as collection:
            return collection.pages_of(website)

    def add(self, address: str) -> None:
        try:
            choice = choose(address)
            Order(self._collection, (choice.start,), choice.prefix)
        except (UrlRejected, ValueError):
            raise Refusal(400, "Enter the address of a public website, such as example.org.") \
                from None
        self._need_the_crawler()
        try:
            with self._library.open(self._collection, create=True) as collection:
                website = collection.add_website(choice)
        except LibraryError as error:
            raise Refusal(409, str(error)) from None
        self.read(str(website.id))

    def read(self, number: str) -> None:
        """Ask for a new crawl, unless one is already on its way."""
        self._need_the_crawler()
        shown = self.find(number)
        if shown.is_busy:
            return
        choice = shown.website.choice
        try:
            self._crawls.add(self._owner, Order(
                self._collection, (choice.start, choice.twin), choice.prefix,
                max_pages=MAX_PAGES, max_depth=MAX_DEPTH, max_seconds=MAX_SECONDS))
        except TooMany:
            raise Refusal(429, "Many websites are waiting to be read. Try again when some are"
                               " done.") from None

    def stop(self, number: str) -> None:
        if (crawl := self.find(number).crawl) is not None:
            self._crawls.cancel(crawl.id, self._owner)

    def remove(self, number: str) -> None:
        """Delete a website with its pages and its crawls."""
        shown = self.find(number)
        if shown.is_busy:  # The crawl would bring its pages back.
            raise Refusal(409, "This website is being read. Stop that first.")
        with self._library.open(self._collection) as collection:
            collection.remove_website(shown.website)
        self._crawls.forget([crawl for crawl in self._crawls.latest(self._owner)
                             if crawl.order.start[0] == shown.website.choice.start])

    def _need_the_crawler(self) -> None:
        if not self.can_read:
            raise Refusal(503, "Reading websites is turned off on this server.")


def owner(collection: str) -> str:
    """Name the crawls of a collection. No API key can have such a name."""
    return f"websites:{collection}"
