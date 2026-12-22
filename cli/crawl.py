"""Crawl named public sites within explicit limits and save a private report.

Only crawl sites you own or are permitted to crawl.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from crawling.job import CrawlLimits, CrawlReport, CrawlScope, Outcome
from crawling.urls import CrawlUrl, UrlRejected, parse_url
from transports.live import NotReady, live_crawler

SCHEMA = "goreecloud.search.crawl-report/1"
DEFAULT_OPERATOR_FILE = "~/.config/goreecloud/search/operator-networks.txt"


def _url(value: str) -> CrawlUrl:
    try:
        return parse_url(value)
    except UrlRejected as error:
        raise argparse.ArgumentTypeError(f"not an accepted URL ({error.reason})") from None


def _parser() -> argparse.ArgumentParser:
    defaults = CrawlLimits()
    parser = argparse.ArgumentParser(prog="python -m cli.crawl", description=__doc__)
    parser.add_argument("start", nargs="+", type=_url, metavar="URL",
                        help="page to start from; only the hosts named here are crawled")
    parser.add_argument("--output", type=Path, metavar="FILE",
                        help="new private file for the JSON report (required to crawl)")
    parser.add_argument("--operator-networks", type=Path, metavar="FILE",
                        default=Path(DEFAULT_OPERATOR_FILE),
                        help="private list of the public networks you own "
                             "(default: %(default)s)")
    parser.add_argument("--address-lookup", type=_url, metavar="URL",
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
    limits.add_argument("--max-depth", type=int, default=2)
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
            f"depth {limits.max_depth}, {limits.max_seconds:g} s, "
            f"{limits.max_total_bytes // 1024 ** 2} MiB, "
            f"{limits.min_delay:g} s between requests")


def _document(report: CrawlReport, start: list[CrawlUrl], scope: CrawlScope,
              limits: CrawlLimits, began: datetime) -> dict[str, object]:
    return {"schema": SCHEMA, "started_at": began.isoformat(timespec="seconds"),
            "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "start": [url.url for url in start],
            "scope": {**asdict(scope), "hosts": sorted(scope.hosts),
                      "ports": sorted(scope.ports)},
            "limits": asdict(limits), **asdict(report),
            "links_rejected": dict(report.links_rejected)}


def _summary(report: CrawlReport) -> str:
    counts = Counter(outcome.reason for outcome in report.outcomes)
    del counts["extracted"]
    skipped = ", ".join(f"{reason} {count}" for reason, count in counts.most_common())
    return (f"Stopped: {report.stopped}. Pages: {len(report.pages)}. "
            f"Requests: {report.requests}. Received: {report.received_bytes} bytes. "
            f"Not visited: {len(report.pending)}."
            + (f"\nSkipped: {skipped}." if skipped else ""))


def main(arguments: list[str] | None = None) -> int:
    parser = _parser()
    options = parser.parse_args(arguments)
    try:
        scope = CrawlScope(frozenset(url.host for url in options.start),
                           include_subdomains=options.include_subdomains,
                           path_prefix=options.path_prefix, allow_http=options.allow_http)
        limits = CrawlLimits(max_pages=options.max_pages, max_depth=options.max_depth,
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
    if options.output is None:
        parser.error("--output is required to crawl")

    stopping: list[int] = []

    def stop(number: int, frame: object) -> None:
        stopping.append(number)
        for repeated in (signal.SIGINT, signal.SIGTERM):
            signal.signal(repeated, signal.default_int_handler)
        _say("Stopping after the current page. Repeat to end without a report.")

    def progress(outcome: Outcome) -> None:
        _say(f"{outcome.status or '---'} {outcome.reason} {outcome.url}")

    try:
        crawler = live_crawler(scope, options.operator_networks.expanduser(),
                               address_lookup=options.address_lookup, limits=limits,
                               cancelled=lambda: bool(stopping), progress=progress)
    except (NotReady, RuntimeError) as error:
        _say(str(error))
        return 2
    except (OSError, ValueError) as error:
        _say(f"The operator file cannot be used: {error}")
        return 2
    try:
        output = os.open(options.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as error:
        _say(f"The report cannot be created: {error.strerror}")
        return 2
    saved = False
    previous = {number: signal.signal(number, stop)
                for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        with os.fdopen(output, "w", encoding="utf-8") as file:
            began = datetime.now(UTC)
            report = crawler.run([url.url for url in options.start])
            json.dump(_document(report, options.start, scope, limits, began), file,
                      ensure_ascii=False, indent=1)
        saved = True
    except KeyboardInterrupt:
        _say("Ended without a report.")
        return 130
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        if not saved:
            options.output.unlink(missing_ok=True)
    _say(f"{_summary(report)}\nReport: {options.output}")
    if report.stopped == "cancelled":
        return 130
    return 0 if report.pages else 1


if __name__ == "__main__":
    raise SystemExit(main())
