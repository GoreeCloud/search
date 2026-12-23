"""Search collections, and the web if asked, for one person or program."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from federation.answer import LEFT_OUT, ProviderError, WebAnswer
from federation.merge import Found, combine
from library.query import MAX_QUERY_CHARS, InvalidQuery
from library.store import Library, LibraryError

MAX_PAGE = 10
OWN_RESULTS = 10
READ_SECONDS = 5.0


class Web(Protocol):
    """The web search service of the owner."""
    service: str

    def ask(self, query: str, page: int) -> WebAnswer:
        """Return web results, or raise ``federation.answer.ProviderError``."""


@dataclass(frozen=True, slots=True)
class Findings:
    """One page of results, and what could not be searched."""
    results: list[Found]
    next_page: int | None
    silent: tuple[str, ...] = ()
    web_failure: str | None = None
    unread: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()  # Why each of ``silent`` did not answer, if known.


def find(library: Library, collections: Iterable[str], query: str, page: int = 1, *,
         web: Web | None = None) -> Findings:
    """Search ``collections``, and the web only when ``web`` is given."""
    if not query.strip() or len(query) > MAX_QUERY_CHARS:
        raise InvalidQuery(f"Enter 1 to {MAX_QUERY_CHARS} characters.")
    answer, failure = WebAnswer(), None
    if web is not None:
        try:
            answer = web.ask(query, page)
        except ProviderError as error:
            failure = error.reason
    own, unread, more = [], [], False
    for name in collections:
        try:
            if not library.exists(name):
                continue
            with library.open(name, read_seconds=READ_SECONDS) as collection:
                found = collection.search(query, limit=OWN_RESULTS,
                                          offset=(page - 1) * OWN_RESULTS)
        except InvalidQuery:
            if web is None:
                raise
            break  # The web may understand what no collection does.
        except (LibraryError, sqlite3.Error, OSError):
            unread.append(name)
            continue
        own.append((name, found.hits))
        more = more or found.total > page * OWN_RESULTS
    return Findings(combine(own, answer.hits),
                    page + 1 if (answer.hits or more) and page < MAX_PAGE else None,
                    (*answer.silent, *answer.left_out), failure, tuple(unread),
                    (*answer.reasons, *[""] * (len(answer.silent) - len(answer.reasons)),
                     *[LEFT_OUT] * len(answer.left_out)))
