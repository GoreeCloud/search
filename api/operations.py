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
from typing import Any

from api.keys import Access, KeyFile, KeysError
from crawls.queue import RANGES, Crawl, Order, Queue, QueueError, TooMany
from federation.search import MAX_PAGE, READ_SECONDS, Web, find
from library.query import MAX_QUERY_CHARS, InvalidQuery
from library.store import MAX_RESULTS, Collection, Library, LibraryError
from serving.http import Request
from serving.limits import Rate

API_VERSION = "1.2.0"
CONTRACT = Path(__file__).with_name("openapi.json")
MAX_OFFSET = 10_000
REQUESTS_PER_MINUTE = 300
WEB_REQUESTS_PER_MINUTE = 30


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


def refusal(problem: Problem) -> Answer:
    return Answer(problem.status,
                  {"error": {"code": problem.code, "message": problem.message}},
                  problem.headers)


def _not_found() -> Problem:
    return Problem(404, "not_found", "There is no such item, or this key may not use it.")


def _invalid(message: str) -> Problem:
    return Problem(400, "invalid_request", message)


def _whole(values: dict[str, Any], name: str, default: int, low: int, high: int) -> int:
    value = values.get(name, default)
    if type(value) is not int or not low <= value <= high:
        raise _invalid(f"{name} must be a whole number from {low} to {high}.")
    return value


class Api:
    def __init__(self, library: Library, keys: KeyFile, hosts: frozenset[str], *,
                 revision: str | None = None, web: Web | None = None,
                 crawls: Queue | None = None,
                 crawls_are_on: Callable[[], bool] = lambda: True,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._library = library
        self._keys = keys
        self._hosts = hosts
        self._revision = revision
        self._web = web
        self._crawls = crawls
        self._crawls_are_on = crawls_are_on
        self._rate = Rate(REQUESTS_PER_MINUTE, clock)
        self._web_rate = Rate(WEB_REQUESTS_PER_MINUTE, clock)
        self._routes = tuple((re.compile(pattern), method, action) for pattern, method, action in (
            (r"/v1", "GET", self._service),
            (r"/v1/openapi\.json", "GET", self._contract),
            (r"/v1/collections", "GET", self._collections),
            (r"/v1/collections/([a-z0-9-]{1,63})/search", "POST", self._search),
            (r"/v1/collections/([a-z0-9-]{1,63})/documents/([1-9][0-9]{0,17})", "GET",
             self._document),
            (r"/v1/web/search", "POST", self._search_web),
            (r"/v1/crawls", "GET", self._list_crawls),
            (r"/v1/crawls", "POST", self._start_crawl),
            (r"/v1/crawls/([0-9a-f]{32})", "GET", self._get_crawl),
            (r"/v1/crawls/([0-9a-f]{32})/cancel", "POST", self._cancel_crawl),
        ))

    def answer(self, request: Request) -> Answer:
        try:
            found = self._answer(request)
            return found if isinstance(found, Answer) else Answer(200, found)
        except Problem as problem:
            return refusal(problem)
        except InvalidQuery as error:
            return refusal(Problem(400, "invalid_query", str(error)))
        except (LibraryError, KeysError, QueueError, sqlite3.Error, OSError):
            return refusal(Problem(503, "unavailable", "This cannot be read now."))

    def _answer(self, request: Request) -> Answer | dict[str, Any]:
        if request.headers.get("host", "").lower() not in self._hosts:
            raise Problem(421, "wrong_host", "This service has another address.")
        scheme, _, key = request.headers.get("authorization", "").partition(" ")
        access = self._keys.recognize(key) if scheme.lower() == "bearer" and key else None
        if access is None:
            raise Problem(401, "unauthorized", "A valid API key is needed.",
                          WWW_Authenticate='Bearer realm="GoreeCloud Search"')
        self._count(self._rate, access)
        if "?" in request.target:
            raise _invalid("Addresses take no parameters. Send a query in the body.")
        allowed = []
        for pattern, method, action in self._routes:
            if match := pattern.fullmatch(request.target):
                if request.method == method:
                    return action(access, request, *match.groups())
                allowed.append(method)
        if allowed:
            raise Problem(405, "method_not_allowed", f"Use {' or '.join(allowed)} here.",
                          Allow=", ".join(allowed))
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
        page = _whole(asked, "page", 1, 1, MAX_PAGE)
        if not asked["query"].strip() or len(asked["query"]) > MAX_QUERY_CHARS:
            raise InvalidQuery(f"Enter 1 to {MAX_QUERY_CHARS} characters.")
        self._count(self._web_rate, access)
        asked_at = datetime.now(UTC).isoformat(timespec="seconds")
        findings = find(self._library, sorted(access.collections), asked["query"], page,
                        web=self._web)
        state = ("unavailable" if findings.web_failure
                 else "partial" if findings.silent else "complete")
        return {"asked_at": asked_at,
                "web": {"service": self._web.service, "state": state,
                        "silent": list(findings.silent)},
                "next_page": findings.next_page,
                "results": [{"url": found.url, "title": found.title, "excerpt": found.excerpt,
                             "published_at": found.published_at,
                             "sources": [{"kind": source.kind, "name": source.name,
                                          "document": source.document}
                                         for source in found.sources][:100]}
                            for found in findings.results[:200]]}

    def _queue(self) -> Queue:
        if self._crawls is None:
            raise Problem(503, "crawls_off", "The owner has not turned crawls on.")
        return self._crawls

    def _start_crawl(self, access: Access, request: Request) -> Answer:
        asked = self._json(request)
        if unknown := asked.keys() - {"collection", "start", "path_prefix",
                                      "include_subdomains", *RANGES}:
            raise _invalid(f"Unknown fields in the body: {len(unknown)}.")
        name, start = asked.get("collection"), asked.get("start")
        prefix, subdomains = asked.get("path_prefix", "/"), asked.get("include_subdomains", False)
        if not (type(name) is str and type(prefix) is str and type(subdomains) is bool
                and type(start) is list
                and all(type(page) is str for page in start)):
            raise _invalid("collection and path_prefix must be text, start a list of addresses,"
                           " and include_subdomains true or false.")
        numbers = {field: _whole(asked, field, 0, *RANGES[field])
                   for field in RANGES if field in asked}
        if name not in access.crawl:
            raise Problem(403, "crawl_not_permitted", "This key may not crawl into it.")
        try:
            order = Order(name, tuple(start), prefix, subdomains, **numbers)
        except ValueError as error:
            raise _invalid(str(error)) from None
        crawls = self._queue()
        if not self._crawls_are_on():
            raise Problem(503, "crawls_off", "The owner has not turned crawls on.")
        try:
            return Answer(202, self._shown(crawls.add(access.name, order)))
        except TooMany as error:
            raise Problem(429, "too_many_crawls", str(error), Retry_After="60") from None

    def _list_crawls(self, access: Access, request: Request) -> dict[str, Any]:
        return {"crawls": [self._shown(crawl) for crawl in self._queue().latest(access.name)]}

    def _get_crawl(self, access: Access, request: Request, identifier: str) -> dict[str, Any]:
        return self._shown(self._queue().find(identifier, access.name))

    def _cancel_crawl(self, access: Access, request: Request, identifier: str) -> dict[str, Any]:
        return self._shown(self._queue().cancel(identifier, access.name))

    @staticmethod
    def _shown(crawl: Crawl | None) -> dict[str, Any]:
        """Return a crawl as the contract has it, without the message for the owner."""
        if crawl is None:
            raise _not_found()
        order = crawl.order
        return {"id": crawl.id, "state": crawl.state, "collection": order.collection,
                "start": list(order.start), "path_prefix": order.path_prefix,
                "include_subdomains": order.include_subdomains,
                **{field: getattr(order, field) for field in RANGES},
                "created_at": crawl.created_at, "started_at": crawl.started_at,
                "ended_at": crawl.ended_at, "cancel_requested": crawl.cancel_requested,
                "pages": crawl.pages, "reason": crawl.reason,
                "outcomes": [{"reason": reason, "count": count}
                             for reason, count in sorted(crawl.outcomes.items())]}

    @staticmethod
    def _count(rate: Rate, access: Access) -> None:
        if seconds := rate.wait(access.name):
            raise Problem(429, "too_many_requests", "Wait before asking again.",
                          Retry_After=str(seconds))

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
