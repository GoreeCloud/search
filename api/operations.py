"""Answer API requests as ``openapi.json`` defines. Performs no network I/O.

The order of checks is fixed: host, key, rate, route, method, permission, body.
A request without a valid key learns nothing, not even which addresses exist.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any, Protocol

from api.keys import Access, KeyFile, KeysError
from federation.answer import ProviderError, WebAnswer
from federation.merge import combine
from library.query import MAX_QUERY_CHARS, InvalidQuery
from library.store import MAX_RESULTS, Collection, Hit, Library, LibraryError

API_VERSION = "1.1.0"
CONTRACT = Path(__file__).with_name("openapi.json")
MAX_BODY_BYTES = 16 * 1024
MAX_OFFSET = 10_000
REQUESTS_PER_MINUTE = 300
WEB_REQUESTS_PER_MINUTE = 30
MAX_WEB_PAGE = 10
OWN_RESULTS = 10
READ_SECONDS = 5.0


class Web(Protocol):
    """The web search service of the owner."""
    service: str

    def ask(self, query: str, page: int) -> WebAnswer:
        """Return web results, or raise ``federation.answer.ProviderError``."""


class Problem(Exception):
    """A request that gets an error answer."""

    def __init__(self, status: int, code: str, message: str, **headers: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.headers = {name.replace("_", "-"): value for name, value in headers.items()}


@dataclass(frozen=True, slots=True)
class Answer:
    status: int
    body: dict[str, Any]
    headers: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Request:
    """A request as received. Header names are lowercase; ``body`` reads it."""
    method: str
    target: str
    headers: Mapping[str, str]
    body: Callable[[], bytes]


def refusal(problem: Problem) -> Answer:
    return Answer(problem.status,
                  {"error": {"code": problem.code, "message": problem.message}},
                  problem.headers)


def _not_found() -> Problem:
    return Problem(404, "not_found", "There is no such item, or this key may not read it.")


def _invalid(message: str) -> Problem:
    return Problem(400, "invalid_request", message)


class _Rate:
    """Count the requests of each key within the current minute."""

    def __init__(self, limit: int, clock: Callable[[], float]) -> None:
        self._limit = limit
        self._clock = clock
        self._lock = Lock()
        self._minute = 0
        self._counts: dict[str, int] = {}

    def check(self, name: str) -> None:
        now = self._clock()
        with self._lock:
            if int(now // 60) != self._minute:
                self._minute, self._counts = int(now // 60), {}
            count = self._counts[name] = self._counts.get(name, 0) + 1
        if count > self._limit:
            raise Problem(429, "too_many_requests", "Wait before asking again.",
                          Retry_After=str(60 - int(now % 60)))


def _whole(values: dict[str, Any], name: str, default: int, low: int, high: int) -> int:
    value = values.get(name, default)
    if type(value) is not int or not low <= value <= high:
        raise _invalid(f"{name} must be a whole number from {low} to {high}.")
    return value


class Api:
    def __init__(self, library: Library, keys: KeyFile, hosts: frozenset[str], *,
                 revision: str | None = None, web: Web | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._library = library
        self._keys = keys
        self._hosts = hosts
        self._revision = revision
        self._web = web
        self._rate = _Rate(REQUESTS_PER_MINUTE, clock)
        self._web_rate = _Rate(WEB_REQUESTS_PER_MINUTE, clock)
        self._routes = tuple((re.compile(pattern), method, action) for pattern, method, action in (
            (r"/v1", "GET", self._service),
            (r"/v1/openapi\.json", "GET", self._contract),
            (r"/v1/collections", "GET", self._collections),
            (r"/v1/collections/([a-z0-9-]{1,63})/search", "POST", self._search),
            (r"/v1/collections/([a-z0-9-]{1,63})/documents/([1-9][0-9]{0,17})", "GET",
             self._document),
            (r"/v1/web/search", "POST", self._search_web),
        ))

    def answer(self, request: Request) -> Answer:
        try:
            return Answer(200, self._answer(request))
        except Problem as problem:
            return refusal(problem)
        except InvalidQuery as error:
            return refusal(Problem(400, "invalid_query", str(error)))
        except (LibraryError, KeysError, sqlite3.Error, OSError):
            return refusal(Problem(503, "unavailable", "This cannot be read now."))

    def _answer(self, request: Request) -> dict[str, Any]:
        if request.headers.get("host", "").lower() not in self._hosts:
            raise Problem(421, "wrong_host", "This service has another address.")
        scheme, _, key = request.headers.get("authorization", "").partition(" ")
        access = self._keys.recognize(key) if scheme.lower() == "bearer" and key else None
        if access is None:
            raise Problem(401, "unauthorized", "A valid API key is needed.",
                          WWW_Authenticate='Bearer realm="GoreeCloud Search"')
        self._rate.check(access.name)
        if "?" in request.target:
            raise _invalid("Addresses take no parameters. Send a query in the body.")
        for pattern, method, action in self._routes:
            if match := pattern.fullmatch(request.target):
                if request.method != method:
                    raise Problem(405, "method_not_allowed", f"Use {method} here.",
                                  Allow=method)
                return action(access, request, *match.groups())
        raise _not_found()

    def _permit(self, access: Access, name: str) -> None:
        if name not in access.collections or not self._library.exists(name):
            raise _not_found()

    def _open(self, access: Access, name: str) -> Collection:
        self._permit(access, name)
        return self._library.open(name, read_seconds=READ_SECONDS)

    def _service(self, access: Access, request: Request) -> dict[str, Any]:
        return {"service": "goreecloud-search", "api_version": API_VERSION,
                "revision": self._revision}

    def _contract(self, access: Access, request: Request) -> dict[str, Any]:
        return json.loads(CONTRACT.read_text(encoding="utf-8"))

    def _collections(self, access: Access, request: Request) -> dict[str, Any]:
        found = []
        for name in sorted(access.collections):
            try:
                with self._open(access, name) as collection:
                    pages = len(collection)
            except Problem:
                continue  # The collection was removed; the key still names it.
            except (LibraryError, sqlite3.Error):
                pages = None
            found.append({"name": name, "pages": pages})
        return {"collections": found}

    def _search(self, access: Access, request: Request, name: str) -> dict[str, Any]:
        self._permit(access, name)
        asked = self._query(request, "limit", "offset")
        limit = _whole(asked, "limit", 10, 1, MAX_RESULTS)
        offset = _whole(asked, "offset", 0, 0, MAX_OFFSET)
        with self._open(access, name) as collection:
            results = collection.search(asked["query"], limit=limit, offset=offset)
        following = offset + len(results.hits)
        more = results.hits and following < results.total and following <= MAX_OFFSET
        return {"total": results.total, "next_offset": following if more else None,
                "results": [{"id": hit.id, "url": hit.url, "title": hit.title,
                             "excerpt": hit.excerpt, "retrieved_at": hit.fetched_at}
                            for hit in results.hits]}

    def _document(self, access: Access, request: Request, name: str,
                  number: str) -> dict[str, Any]:
        with self._open(access, name) as collection:
            page = collection.get(int(number))
        if page is None:
            raise _not_found()
        return {"id": int(number), "url": page.url, "title": page.title, "text": page.text,
                "sha256": page.sha256, "engine": page.engine, "retrieved_at": page.fetched_at}

    def _search_web(self, access: Access, request: Request) -> dict[str, Any]:
        if self._web is None or not access.web:
            raise Problem(403, "web_not_permitted", "This key may not search the web.")
        asked = self._query(request, "page")
        query, page = asked["query"], _whole(asked, "page", 1, 1, MAX_WEB_PAGE)
        if not query.strip() or len(query) > MAX_QUERY_CHARS:
            raise InvalidQuery(f"Use 1 to {MAX_QUERY_CHARS} characters.")
        self._web_rate.check(access.name)
        asked_at = datetime.now(UTC).isoformat(timespec="seconds")
        try:
            answer = self._web.ask(query, page)
            state = "partial" if answer.silent else "complete"
        except ProviderError:
            answer, state = WebAnswer(), "unavailable"
        results = combine(self._own(access, query, page), answer.hits)
        return {"asked_at": asked_at,
                "web": {"service": self._web.service, "state": state,
                        "silent": list(answer.silent)},
                "next_page": page + 1 if answer.hits and page < MAX_WEB_PAGE else None,
                "results": [{"url": found.url, "title": found.title, "excerpt": found.excerpt,
                             "published_at": found.published_at,
                             "sources": [{"kind": source.kind, "name": source.name,
                                          "document": source.document}
                                         for source in found.sources][:100]}
                            for found in results[:200]]}

    def _own(self, access: Access, query: str, page: int) -> list[tuple[str, tuple[Hit, ...]]]:
        """Search what the key may read. What cannot be searched is left out."""
        found = []
        for name in sorted(access.collections):
            try:
                with self._open(access, name) as collection:
                    found.append((name, collection.search(
                        query, limit=OWN_RESULTS, offset=(page - 1) * OWN_RESULTS).hits))
            except (Problem, InvalidQuery, LibraryError, sqlite3.Error):
                continue
        return found

    def _query(self, request: Request, *others: str) -> dict[str, Any]:
        """Return a body that has a query and nothing beyond ``others``."""
        asked = self._json(request)
        if unknown := asked.keys() - {"query", *others}:
            raise _invalid(f"Unknown fields in the body: {len(unknown)}.")
        if type(asked.get("query")) is not str:
            raise _invalid("query must be text.")
        return asked

    @staticmethod
    def _json(request: Request) -> dict[str, Any]:
        kind = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if kind != "application/json":
            raise Problem(415, "unsupported_media_type", "Send application/json.")
        try:
            content = json.loads(request.body().decode("utf-8"))
        except (ValueError, RecursionError):
            raise _invalid("The body is not valid JSON.") from None
        if type(content) is not dict:
            raise _invalid("The body must be a JSON object.")
        return content
