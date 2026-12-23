"""Crawl named public sites within explicit limits into a private collection.

Only crawl sites you own or are permitted to crawl.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from adapters.extraction import ENGINE
from cli.settings import Settings, SettingsError, read_settings
from crawling.freshness import Known
from crawling.job import CrawlLimits, CrawlReport, CrawlScope, Outcome, Progress
from crawling.resume import continuation
from crawling.urls import CrawlUrl, UrlRejected, parse_url
from library.records import REPORT_SCHEMA, load_report, to_harvest
from library.store import Collection, Library, LibraryError
from transports.live import NotReady, live_crawler

DEFAULT_DEPTH = 2


def _url(value: str) -> CrawlUrl:
    try:
        return parse_url(value)
    except UrlRejected as error:
        raise argparse.ArgumentTypeError(f"not an accepted URL ({error.reason})") from None


def _parser(prog: str, settings: Settings) -> argparse.ArgumentParser:
    defaults = CrawlLimits()
    parser = argparse.ArgumentParser(prog=prog, description=__doc__, allow_abbrev=False)
    parser.add_argument("start", nargs="*", type=_url, metavar="URL",
                        help="page to start from; only the hosts named here are crawled")
    parser.add_argument("--resume", type=Path, metavar="REPORT",
                        help="go on from this report of an earlier crawl without asking for "
                             "finished pages again; without a URL, its scope applies")
    parser.add_argument("--output", type=Path, metavar="FILE",
                        help="save the JSON report in this new private file")
    parser.add_argument("--into", metavar="COLLECTION",
                        help="add the pages to this collection, creating it if needed")
    parser.add_argument("--refetch", action="store_true",
                        help="read every page in full, even if it did not change since it was "
                             "added to the collection")
    parser.add_argument("--operator-networks", type=Path, metavar="FILE",
                        default=Path(settings.operator_networks),
                        help="private list of the public networks you own "
                             "(default: %(default)s)")
    parser.add_argument("--address-lookup", type=_url, metavar="URL",
                        default=settings.address_lookup,
                        help="page that reports your public address, which is then "
                             "never crawled; needed when this host has none of its own")
    parser.add_argument("--plan", action="store_true",
                        help="show the scope and limits, then stop without any request")
    scope = parser.add_argument_group("scope")
    scope.add_argument("--include-subdomains", action="store_true")
    scope.add_argument("--path-prefix", default="/", metavar="/PATH/")
    scope.add_argument("--allow-http", action="store_true",
                       help="also accept unencrypted pages")
    limits = parser.add_argument_group("limits")
    limits.add_argument("--max-pages", type=int, default=20)
    limits.add_argument("--max-depth", type=int,
                        help=f"links to follow from a start page (default: {DEFAULT_DEPTH})")
    limits.add_argument("--max-sitemaps", type=int, default=defaults.max_sitemaps,
                        help="sitemaps to read when a site names them; 0 for none "
                             "(default: %(default)s)")
    limits.add_argument("--max-seconds", type=float, default=300.0)
    limits.add_argument("--delay", type=float, default=defaults.min_delay,
                        help="least seconds between requests to a host")
    return parser


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _describe(scope: CrawlScope, limits: CrawlLimits) -> str:
    hosts = ", ".join(sorted(scope.hosts))
    return (f"Hosts: {hosts}{' and subdomains' if scope.include_subdomains else ''}\n"
            f"Paths: {scope.path_prefix}   Unencrypted pages: "
            f"{'accepted' if scope.allow_http else 'refused'}\n"
            f"Limits: {limits.max_pages} pages, {limits.max_requests} requests, "
            f"depth {limits.max_depth}, "
            f"{limits.max_sitemaps} sitemaps, {limits.max_seconds:g} s, "
            f"{limits.max_total_bytes // 1024 ** 2} MiB, "
            f"{limits.min_delay:g} s between requests")


def _document(report: CrawlReport, start: list[CrawlUrl], scope: CrawlScope,
              limits: CrawlLimits, began: datetime,
              earlier: Progress) -> dict[str, object]:
    return {"schema": REPORT_SCHEMA, "started_at": began.isoformat(timespec="seconds"),
            "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "start": [url.url for url in start],
            "scope": {**asdict(scope), "hosts": sorted(scope.hosts),
                      "ports": sorted(scope.ports)},
            "limits": asdict(limits), **asdict(report),
            "links_rejected": dict(report.links_rejected),
            "earlier": {"visited": sorted(earlier.visited),
                        "content": sorted(earlier.content),
                        "sitemaps": sorted(earlier.sitemaps)}}


def _summary(report: CrawlReport) -> str:
    counts = Counter(outcome.reason for outcome in report.outcomes)
    del counts["extracted"], counts["unchanged"]
    skipped = ", ".join(f"{reason} {count}" for reason, count in counts.most_common())
    return (f"Stopped: {report.stopped}. Pages: {len(report.pages)}. "
            f"Unchanged: {len(report.unchanged)}. "
            f"Requests: {report.requests}. Received: {report.received_bytes} bytes. "
            f"Not visited: {len(report.pending) + len(report.pending_sitemaps)}."
            + (f"\nSkipped: {skipped}." if skipped else ""))


def main(arguments: list[str] | None = None, *, prog: str = "python -m cli.crawl",
         on_report: Callable[[dict[str, object]], None] = lambda report: None,
         on_outcome: Callable[[Outcome], None] = lambda outcome: None,
         cancelled: Callable[[], bool] = lambda: False) -> int:
    try:
        settings = read_settings()
    except SettingsError as error:
        _say(str(error))
        return 2
    parser = _parser(prog, settings)
    options = parser.parse_args(arguments)
    try:
        earlier, depth = Progress(), DEFAULT_DEPTH
        if options.resume is not None:
            try:
                left = continuation(load_report(options.resume))
            except (OSError, ValueError) as error:
                parser.error(f"{options.resume} cannot be continued: {error}")
            earlier, depth = left.progress, left.max_depth
        elif not options.start:
            parser.error("name a page to start from")
        if options.start:
            scope = CrawlScope(frozenset(url.host for url in options.start),
                               include_subdomains=options.include_subdomains,
                               path_prefix=options.path_prefix,
                               allow_http=options.allow_http)
        elif (options.include_subdomains or options.allow_http or options.path_prefix != "/"):
            parser.error("name the start pages as well to change the scope")
        else:
            scope = left.scope
            options.start = [parse_url(url) for url in left.start]
        limits = CrawlLimits(max_pages=options.max_pages,
                             max_depth=(depth if options.max_depth is None
                                        else options.max_depth),
                             max_sitemaps=options.max_sitemaps,
                             max_requests=min(4 * options.max_pages + 10, 40_000),
                             max_seconds=options.max_seconds, min_delay=options.delay)
        outside = [reason for url in options.start if (reason := scope.rejection(url))]
        if outside:
            parser.error(f"a start page is out of scope ({outside[0]})")
    except ValueError as error:
        parser.error(str(error))
    _say(_describe(scope, limits))
    if options.plan:
        return 0
    if options.output is None and options.into is None:
        parser.error("name a collection with --into, or a report file with --output")

    stopping: list[int] = []

    def stop(number: int, frame: object) -> None:
        stopping.append(number)
        for repeated in (signal.SIGINT, signal.SIGTERM):
            signal.signal(repeated, signal.default_int_handler)
        _say("Stopping after the current page. Repeat to end without a result.")

    def progress(outcome: Outcome) -> None:
        _say(f"{outcome.status or '---'} {outcome.reason} {outcome.url}")
        on_outcome(outcome)

    collection: Collection | None = None

    def known(url: str) -> Known | None:
        return None if collection is None or options.refetch else collection.known(url, ENGINE)

    try:
        crawler = live_crawler(scope, options.operator_networks.expanduser(),
                               address_lookup=options.address_lookup, limits=limits,
                               known=known, cancelled=lambda: bool(stopping) or cancelled(),
                               progress=progress)
    except (NotReady, RuntimeError) as error:
        _say(str(error))
        return 2
    except (OSError, ValueError) as error:
        _say(f"The operator file cannot be used: {error}"
             + ("\nRun 'gc-search setup' to make it." if isinstance(error, FileNotFoundError)
                else ""))
        return 2
    saved, output, previous = False, None, {}
    try:
        # Both destinations are proved usable before the first request.
        if options.into is not None:
            collection = Library(Path(settings.collections).expanduser()).open(
                options.into, create=True)
        if options.output is not None:
            try:
                output = os.open(options.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except OSError as error:
                saved = True  # Whatever is there now is not ours to remove.
                _say(f"The result cannot be saved: {error.strerror}")
                return 2
        previous = {number: signal.signal(number, stop)
                    for number in (signal.SIGINT, signal.SIGTERM)}
        began = datetime.now(UTC)
        report = crawler.run([url.url for url in options.start], earlier)
        document = json.loads(json.dumps(
            _document(report, options.start, scope, limits, began, earlier)))
        on_report(document)
        if output is not None:
            with os.fdopen(output, "w", encoding="utf-8") as file:
                output = None
                json.dump(document, file, ensure_ascii=False, indent=1)
            saved = True
            _say(f"Report: {options.output}")
        if collection is not None:
            changes = asdict(collection.add(to_harvest(document)))
            _say(f"Collection {options.into}: "
                 + ", ".join(f"{count} {kind}" for kind, count in changes.items()))
    except KeyboardInterrupt:
        _say("Ended without a result.")
        return 130
    except (LibraryError, sqlite3.Error) as error:
        _say(f"The collection {options.into} cannot be used: {error}")
        return 2
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        if collection is not None:
            collection.close()
        if output is not None:
            os.close(output)
        if options.output is not None and not saved:
            options.output.unlink(missing_ok=True)
    _say(_summary(report))
    if report.stopped == "cancelled":
        return 130
    # Going on from a crawl that had no page left is not a failure either.
    nothing_left = options.resume is not None and not (report.outcomes or report.pending)
    return 0 if report.pages or report.unchanged or nothing_left else 1


if __name__ == "__main__":
    raise SystemExit(main())
