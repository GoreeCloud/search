"""Search the web and your own collections in one list.

The words are sent to the web search service in your settings, which passes
them to search engines. 'gc-search search' never sends anything.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from cli.background import STATE_FOLDER
from cli.library import printable
from cli.settings import Settings, SettingsError, read_settings
from federation.answer import explain_silent
from federation.pauses import Pauses, PatientWeb
from federation.search import MAX_PAGE, Web, find
from library.query import InvalidQuery
from library.store import Library
from transports.provider import WebSearch


def web_search(settings: Settings) -> Web | None:
    """Return the service in the settings, or ``None`` while web search is off."""
    if settings.web_search is None:
        return None
    try:
        service = WebSearch(settings.web_search, settings.web_language,
                            engines=settings.web_engines and settings.web_engines.replace("|", ","),
                            address=settings.web_search_address)
    except ValueError as error:
        raise SettingsError(f"web_search cannot be used: {error}") from None
    if settings.web_engines is None:
        return service  # The service chooses, so it also has to spare its engines.
    names = [name.strip() for name in settings.web_engines.split(",")]
    return PatientWeb(service, names,
                      Pauses(Path(STATE_FOLDER).expanduser() / "engine-pauses.json"),
                      last_resort=settings.web_last_resort)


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
        print("Web search is off. Run 'gc-search setup' to name a service.\n"
              "'gc-search search COLLECTION WORDS' finds your own pages.", file=sys.stderr)
        return 2
    words = " ".join(options.words) or input("Search the web: ")
    library = Library(Path(settings.collections).expanduser())
    try:
        findings = find(library, list(library.names()), words, options.page, web=service)
    except InvalidQuery as error:
        print(error, file=sys.stderr)
        return 2
    for name in findings.unread:
        print(f"{name} cannot be searched now.", file=sys.stderr)
    failure, results = findings.web_failure, findings.results
    if failure:
        print(f"The web could not be searched: {failure}. These are your own pages.",
              file=sys.stderr)
    if options.json:
        print(json.dumps({"service": service.service, "failure": failure,
                          "silent": findings.silent,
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
    if findings.silent:
        named = ", ".join(explain_silent(findings.silent, findings.reasons))
        print(f"Did not answer: {named}.", file=sys.stderr)
    return 0 if results else 1
