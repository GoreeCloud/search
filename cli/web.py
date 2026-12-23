"""Search the web and your own collections in one list.

The words are sent to the web search service in your settings, which passes
them to search engines. 'gc-search search' never sends anything.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path

from cli.library import printable
from cli.settings import Settings, SettingsError, read_settings
from federation.answer import ProviderError, WebAnswer
from federation.merge import combine
from library.query import MAX_QUERY_CHARS, InvalidQuery
from library.store import Hit, Library, LibraryError
from transports.provider import MAX_PAGE, WebSearch

OWN_RESULTS = 10


def web_search(settings: Settings) -> WebSearch | None:
    """Return the service in the settings, or ``None`` while web search is off."""
    if settings.web_search is None:
        return None
    try:
        return WebSearch(settings.web_search, settings.web_language)
    except ValueError as error:
        raise SettingsError(f"web_search cannot be used: {error}") from None


def _own(library: Library, words: str, page: int) -> list[tuple[str, tuple[Hit, ...]]]:
    found = []
    for name in library.names():
        try:
            with library.open(name, read_seconds=5.0) as collection:
                found.append((name, collection.search(
                    words, limit=OWN_RESULTS, offset=(page - 1) * OWN_RESULTS).hits))
        except InvalidQuery:
            continue  # The web may understand what a collection does not.
        except (LibraryError, sqlite3.Error):
            print(f"{name} cannot be searched now.", file=sys.stderr)
    return found


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="gc-search web", description=__doc__, allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("words", nargs="*",
                        help="leave out to be asked; they then stay out of the shell history")
    parser.add_argument("--limit", type=int, default=10, choices=range(1, 101),
                        metavar="1-100")
    parser.add_argument("--page", type=int, default=1, choices=range(1, MAX_PAGE + 1),
                        metavar=f"1-{MAX_PAGE}")
    parser.add_argument("--json", action="store_true")
    options = parser.parse_args(arguments)
    try:
        settings = read_settings()
        service = web_search(settings)
    except SettingsError as error:
        print(error, file=sys.stderr)
        return 2
    if service is None:
        print("Web search is off. Name a service in the settings; see docs/WEB-SEARCH.md.\n"
              "'gc-search search COLLECTION WORDS' finds your own pages.", file=sys.stderr)
        return 2
    words = " ".join(options.words) or input("Search the web: ")
    if not words.strip() or len(words) > MAX_QUERY_CHARS:
        print(f"Enter 1 to {MAX_QUERY_CHARS} characters.", file=sys.stderr)
        return 2
    failure = None
    try:
        answer = service.ask(words, options.page)
    except ProviderError as error:
        answer, failure = WebAnswer(), error.reason
        print(f"The web could not be searched: {failure}. These are your own pages.",
              file=sys.stderr)
    own = _own(Library(Path(settings.collections).expanduser()), words, options.page)
    results = combine(own, answer.hits)
    if options.json:
        print(json.dumps({"service": service.service, "failure": failure,
                          "silent": answer.silent,
                          "results": [asdict(page) for page in results]}, ensure_ascii=True))
        return 0 if results else 1
    for page in results[:options.limit]:
        sources = ", ".join(
            f"web: {source.name}" if source.kind == "web"
            else f"collection: {source.name} {source.document}" for source in page.sources)
        print(f"{printable(page.title) or '(no title)'}\n    {page.url}\n"
              f"    {printable(page.excerpt)}\n    [{sources}]\n")
    print(f"{len(results)} found, {min(len(results), options.limit)} shown."
          + ("" if failure else f" Asked {service.service}."))
    if answer.silent:
        print(f"Did not answer: {', '.join(answer.silent)}.", file=sys.stderr)
    return 0 if results else 1
