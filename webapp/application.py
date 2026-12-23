"""Decide what a signed-in person gets. Performs no network I/O itself.

A web server in front must let nobody through who has not signed in, remove
the account header that a visitor sends, and set it from the sign-in alone.
Search then still serves only accounts on its own list.
"""
from __future__ import annotations

import re
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qsl

from crawling.urls import parse_url
from federation.search import MAX_PAGE, READ_SECONDS, Web, find
from library.query import InvalidQuery
from library.store import Library, LibraryError
from serving.http import Refused, Reply, Request
from serving.limits import Rate
from webapp import pages
from webapp.people import People, PeopleError, Person

ACCOUNT_HEADER = "x-authentik-uid"
REQUESTS_PER_MINUTE = 300
SEARCHES_PER_MINUTE = 30
_STATIC = Path(__file__).with_name("static")
_FILES = {"/icon.svg": "image/svg+xml", "/tokens.css": "text/css; charset=utf-8",
          "/search.css": "text/css; charset=utf-8"}
_DOCUMENT = re.compile(r"/pages/([a-z0-9-]{1,63})/([1-9][0-9]{0,17})")


class WebPage:
    """An application for ``serving.http``."""

    def __init__(self, library: Library, people: People, address: str, *,
                 web: Web | None = None, sign_in: str | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        """``address`` is where people open the page; ``sign_in`` where they sign in."""
        self._origin = _origin(address)
        self._library = library
        self._people = people
        self._web = web
        self._requests = Rate(REQUESTS_PER_MINUTE, clock)
        self._searches = Rate(SEARCHES_PER_MINUTE, clock)
        # A search sent after the sign-in has expired is answered by a detour there.
        targets = " ".join(filter(None, ("'self'", sign_in and _origin(sign_in))))
        self._headers = {
            "Content-Security-Policy":
                "default-src 'none'; style-src 'self'; img-src 'self'; base-uri 'none'; "
                f"frame-ancestors 'none'; form-action {targets}",
            "Cache-Control": "no-store", "Cross-Origin-Opener-Policy": "same-origin",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
            "Referrer-Policy": "same-origin", "X-Content-Type-Options": "nosniff",
            "X-Robots-Tag": "noindex, nofollow",
        }

    def reply(self, request: Request) -> Reply:
        if request.headers.get("host", "").lower() != self._origin.partition("://")[2]:
            raise Refused(421, "wrong_host", "This page has another address.")
        person = self._recognize(request)
        if isinstance(person, Reply):
            return person
        if seconds := self._requests.wait(person.name):
            return self._wait(person, seconds)
        path, _, query = request.target.partition("?")
        try:
            return self._page(request, person, path, query)
        except InvalidQuery as error:
            return self._problem(400, "That cannot be searched", str(error), person)
        except (LibraryError, sqlite3.Error, OSError):
            return self._problem(503, "This cannot be read now", "Try again in a moment.", person)

    def refuse(self, problem: Refused) -> Reply:
        return self._problem(problem.status, "This did not work", problem.message)

    def _recognize(self, request: Request) -> Person | Reply:
        account = request.headers.get(ACCOUNT_HEADER, "")
        if not account:
            return self._problem(401, "Please sign in", "Nobody is signed in.")
        try:
            person = self._people.recognize(account)
        except PeopleError:
            return self._problem(503, "Search is not ready", "Its list of people cannot be read.")
        return person or self._problem(
            403, "This account may not use Search", "Ask the owner of this server for access.")

    def _page(self, request: Request, person: Person, path: str, query: str) -> Reply:
        if path == "/" and request.method == "POST":
            if not self._sent_from_here(request):
                return self._problem(403, "This search came from another website",
                                     "Open Search and try again.", person)
            if request.headers.get("content-type", "").partition(";")[0].strip().lower() \
                    != "application/x-www-form-urlencoded":
                return self._problem(415, "That cannot be searched", "Use the form.", person)
            return self._search(person, request.body().decode("utf-8", "replace"))
        if request.method != "GET":
            reply = self._problem(405, "This is not possible here", "Use the links.", person)
            return Reply(reply.status, reply.content, {**reply.headers, "Allow": "GET"})
        if path == "/" and query:
            return self._search(person, query)
        if path == "/":
            return self._html(pages.start(person, self._service(person)))
        if path == "/help" and not query:
            return self._html(pages.explain(person, self._service(person)))
        if path in _FILES and not query:
            content = (_STATIC / path[1:]).read_bytes()
            return Reply(200, content, {**self._headers, "Content-Type": _FILES[path],
                                        "Cache-Control": "private, max-age=3600"})
        if (match := _DOCUMENT.fullmatch(path)) and not query:
            name, number = match[1], int(match[2])
            if name in person.collections and self._library.exists(name):
                with self._library.open(name, read_seconds=READ_SECONDS) as collection:
                    record = collection.get(number)
                if record is not None:
                    return self._html(pages.document(person, name, record))
        return self._problem(404, "There is no such page", "It may have been deleted.", person)

    def _sent_from_here(self, request: Request) -> bool:
        site = request.headers.get("sec-fetch-site")
        if site is not None:
            return site == "same-origin"
        return request.headers.get("origin") == self._origin

    def _service(self, person: Person) -> str | None:
        return self._web.service if self._web is not None and person.web else None

    def _search(self, person: Person, form: str) -> Reply:
        try:
            fields = parse_qsl(form, keep_blank_values=True, strict_parsing=True,
                               max_num_fields=5, errors="replace")
        except ValueError:
            raise InvalidQuery("Use the form to search.") from None
        asked = dict(fields)
        page = asked.get("page", "1")
        if len(asked) != len(fields) or asked.keys() - {"q", "where", "page"} \
                or asked.get("where", pages.EVERYTHING) not in (pages.EVERYTHING, pages.OWN) \
                or page not in map(str, range(1, MAX_PAGE + 1)):
            raise InvalidQuery("Use the form to search.")
        query, where = asked.get("q", ""), asked.get("where", pages.EVERYTHING)
        if seconds := self._searches.wait(person.name):
            return self._wait(person, seconds)
        web = self._web if person.web and where == pages.EVERYTHING else None
        findings = find(self._library, person.collections, query, int(page), web=web)
        return self._html(pages.results(person, self._service(person), query, where,
                                        int(page), findings))

    def _html(self, content: bytes, status: int = 200) -> Reply:
        return Reply(status, content,
                     {**self._headers, "Content-Type": "text/html; charset=utf-8"})

    def _problem(self, status: int, heading: str, message: str,
                 person: Person | None = None) -> Reply:
        return self._html(pages.problem(heading, message, person), status)

    def _wait(self, person: Person, seconds: int) -> Reply:
        reply = self._problem(429, "Too many searches", f"Wait {seconds} seconds.", person)
        return Reply(reply.status, reply.content,
                     {**reply.headers, "Retry-After": str(seconds)})


def _origin(address: str) -> str:
    url = parse_url(address)
    if url.scheme != "https" or url.target != "/":
        raise ValueError("a page address looks like https://search.example.org/")
    return url.origin
