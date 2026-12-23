"""Work out from the report of an earlier crawl what is left to do.

Finished pages are not requested again. Pages that failed for a reason that may
pass, such as a timeout or a server error, are tried once more. Every address
still goes through the complete admission sequence of the new job.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from crawling.job import CrawlScope, Progress
from crawling.urls import parse_url

TEMPORARY = frozenset({
    "connection_failed", "host_abandoned", "host_backoff", "protocol_error",
    "resolution_failed", "robots_unavailable", "timeout", "tls_failed",
    "transport_failed",
})


@dataclass(frozen=True, slots=True)
class Continuation:
    """The choices of the earlier crawl and how far it came."""
    start: tuple[str, ...]
    scope: CrawlScope
    max_depth: int
    progress: Progress


def _flag(value: Any) -> bool:
    if type(value) is not bool:
        raise ValueError("the report is damaged")
    return value


def _address(value: str) -> str:
    if parse_url(value).url != value:
        raise ValueError("the report is damaged")
    return value


def continuation(report: Any) -> Continuation:
    """Read a report of ``cli.crawl``; raise ``ValueError`` if it is not usable."""
    try:
        chosen, earlier = report["scope"], report.get("earlier", {})
        scope = CrawlScope(frozenset(chosen["hosts"]),
                           include_subdomains=_flag(chosen["include_subdomains"]),
                           path_prefix=chosen["path_prefix"],
                           allow_http=_flag(chosen["allow_http"]),
                           ports=frozenset(map(int, chosen["ports"])))
        again = {_address(outcome["url"]): int(outcome["depth"]) for outcome in report["outcomes"]
                 if outcome["reason"] in TEMPORARY or outcome["status"] >= 500}
        pages, unchanged = report["pages"], report.get("unchanged", [])
        visited = {*earlier.get("visited", []),
                   *(outcome["url"] for outcome in report["outcomes"]),
                   *(page[name] for page in pages for name in ("url", "requested_url")),
                   *(page["url"] for page in unchanged)}
        read = {*earlier.get("sitemaps", []),
                *(url for url, reason in report.get("sitemaps", {}).items()
                  if reason not in TEMPORARY)}
        waiting = [url for url in (*report.get("pending_sitemaps", []),
                                   *report.get("sitemaps", {}))
                   if _address(url) not in read]
        return Continuation(
            tuple(map(_address, report["start"])), scope,
            int(report["limits"]["max_depth"]),
            Progress(pending=(*((_address(url), int(depth)) for url, depth in report["pending"]),
                              *again.items()),
                     visited=frozenset(visited - again.keys()),
                     content=frozenset((*earlier.get("content", []),
                                        *(page["sha256"] for page in (*pages, *unchanged)))),
                     pending_sitemaps=tuple(dict.fromkeys(waiting)),
                     sitemaps=frozenset(read)))
    except (KeyError, TypeError, AttributeError, OverflowError):
        raise ValueError("the report is damaged") from None
