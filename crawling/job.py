"""One bounded, sequential crawl over an injected transport and resolver.

This module decides; it never connects. Each request passes, in order: scope,
robots rules, crawl delay, job budgets, and destination admission. Redirects
repeat the whole sequence for every hop. No cookie, credential or referrer is
ever sent, and retrieved content is only ever treated as data.
"""
from __future__ import annotations

import time
from collections import Counter, deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Protocol

from adapters.extraction import MAX_INPUT_BYTES
from crawling.content import (ContentRejected, PageLinks, decode_body,
                              html_as_utf8)
from crawling.egress import Destination, EgressDenied, EgressPolicy, Resolver
from crawling.freshness import Known, version_marks
from crawling.reading import DocumentReader
from crawling.robots import (DENY_ALL, MAX_ROBOTS_BYTES, PRODUCT_TOKEN,
                             RobotsRules, rules_for_status)
from crawling.sitemap import (MAX_SITEMAP_BYTES, MAX_SITEMAP_URLS,
                              SitemapReader)
from crawling.urls import (CrawlUrl, UrlRejected, parse_url, resolve_reference,
                           validate_host)

REDIRECTS = frozenset({301, 302, 303, 307, 308})
BACKOFF = frozenset({429, 503})
REQUEST_HEADERS: Mapping[str, str] = MappingProxyType({
    "user-agent": f"{PRODUCT_TOKEN}/0.1 (+https://github.com/GoreeCloud/search)",
    "accept": "text/html,application/xhtml+xml;q=0.9",
    "accept-encoding": "gzip",
})


class TransportError(Exception):
    """The transport could not complete a request; ``reason`` is a stable code.

    ``body_too_large`` describes the page. Every other reason counts against
    the host.
    """

    def __init__(self, reason: str = "transport_failed") -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Response:
    """A response as received. Header names are lowercase."""
    status: int
    headers: Mapping[str, str]
    body: bytes
    peer_address: str


class Transport(Protocol):
    def get(self, destination: Destination, url: CrawlUrl,
            headers: Mapping[str, str], max_bytes: int,
            timeout: float) -> Response:
        """Make one GET request without following redirects.

        Connect only to ``destination.address``; use ``destination.host`` for
        TLS verification, SNI and the Host header. Raise
        :class:`TransportError` on failure, on timeout, and as soon as a body
        exceeds ``max_bytes``.
        """


@dataclass(frozen=True, slots=True)
class CrawlScope:
    """Where a job may go. Only named hosts are ever in scope."""
    hosts: frozenset[str]
    include_subdomains: bool = False
    path_prefix: str = "/"
    allow_http: bool = False
    ports: frozenset[int] = frozenset({80, 443})

    def __post_init__(self) -> None:
        if not self.hosts:
            raise ValueError("scope needs at least one host")
        if any(validate_host(host) != host for host in self.hosts):
            raise ValueError("scope hosts must be canonical")
        if not (self.path_prefix.startswith("/") and self.path_prefix.endswith("/")):
            raise ValueError("path_prefix must start and end with '/'")

    def rejection(self, url: CrawlUrl, *, any_path: bool = False) -> str | None:
        """Return why ``url`` is out of scope, or ``None`` if it is inside."""
        if url.scheme == "http" and not self.allow_http:
            return "insecure_scheme"
        if url.port not in self.ports:
            return "port_out_of_scope"
        if url.host not in self.hosts and not (
                self.include_subdomains
                and any(url.host.endswith(f".{host}") for host in self.hosts)):
            return "host_out_of_scope"
        if not any_path and not f"{url.path}/".startswith(self.path_prefix):
            return "path_out_of_scope"
        return None


@dataclass(frozen=True, slots=True)
class CrawlLimits:
    """Job budgets, each capped by ``CEILINGS``.

    ``max_depth``, ``max_redirects`` and ``max_sitemaps`` may be zero.
    """
    max_pages: int = 100
    max_requests: int = 400
    max_depth: int = 3
    max_redirects: int = 5
    max_links_per_page: int = 500
    max_frontier: int = 5_000
    max_total_bytes: int = 32 * 1024 * 1024
    max_seconds: float = 900.0
    request_timeout: float = 20.0
    min_delay: float = 1.0
    max_crawl_delay: float = 30.0
    max_host_failures: int = 3
    max_sitemaps: int = 10

    def __post_init__(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            usable = value > 0 or (value == 0 and item.name in _MAY_BE_ZERO)
            if not (usable and value <= CEILINGS[item.name]):
                raise ValueError(f"{item.name} is outside its permitted range")
        if self.max_total_bytes < MAX_INPUT_BYTES:
            raise ValueError("max_total_bytes cannot hold one page")
        if self.min_delay < MIN_DELAY_FLOOR:
            raise ValueError("min_delay is below the politeness floor")


MIN_DELAY_FLOOR = 0.5
_MAY_BE_ZERO = frozenset({"max_depth", "max_redirects", "max_sitemaps"})
CEILINGS: Mapping[str, float] = MappingProxyType({
    "max_pages": 10_000, "max_requests": 40_000, "max_depth": 10,
    "max_redirects": 10, "max_links_per_page": 2_000, "max_frontier": 50_000,
    "max_total_bytes": 1024 ** 3, "max_seconds": 86_400, "request_timeout": 60,
    "min_delay": 3_600, "max_crawl_delay": 3_600, "max_host_failures": 10,
    "max_sitemaps": 1_000,
})


@dataclass(frozen=True, slots=True)
class Page:
    """Extracted text with the evidence of where and when it was retrieved."""
    url: str
    requested_url: str
    depth: int
    fetched_at: str
    sha256: str
    title: str
    text: str
    engine: str
    etag: str = ""
    modified: str = ""
    links: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Unchanged:
    """A page that the site confirmed to be the same as the one already kept."""
    url: str
    sha256: str
    checked_at: str


@dataclass(frozen=True, slots=True)
class Outcome:
    """What happened to one admitted URL. ``status`` is 0 without a response."""
    url: str
    depth: int
    reason: str
    status: int = 0


@dataclass(slots=True)
class CrawlReport:
    stopped: str = "complete"
    pages: list[Page] = field(default_factory=list)
    unchanged: list[Unchanged] = field(default_factory=list)
    outcomes: list[Outcome] = field(default_factory=list)
    links_rejected: Counter[str] = field(default_factory=Counter)
    robots_failures: dict[str, str] = field(default_factory=dict)
    sitemaps: dict[str, str] = field(default_factory=dict)
    pending: tuple[tuple[str, int], ...] = ()
    pending_sitemaps: tuple[str, ...] = ()
    requests: int = 0
    received_bytes: int = 0


@dataclass(frozen=True, slots=True)
class Progress:
    """How far an earlier job came, so that a new one can go on from there."""
    pending: tuple[tuple[str, int], ...] = ()
    visited: frozenset[str] = frozenset()
    content: frozenset[str] = frozenset()
    pending_sitemaps: tuple[str, ...] = ()
    sitemaps: frozenset[str] = frozenset()


class _Stop(Exception):
    """A job budget is spent or the job was cancelled."""


class _Skip(Exception):
    """This URL yields nothing; the job continues."""

    def __init__(self, reason: str, status: int = 0) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


class Crawler:
    """Run one job. An instance keeps job state and is used once."""

    def __init__(self, scope: CrawlScope, transport: Transport,
                 resolver: Resolver, reader: DocumentReader, *,
                 limits: CrawlLimits | None = None,
                 egress: EgressPolicy | None = None,
                 sitemap_reader: SitemapReader | None = None,
                 known: Callable[[str], Known | None] = lambda url: None,
                 cancelled: Callable[[], bool] = lambda: False,
                 progress: Callable[[Outcome], None] = lambda outcome: None,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._scope = scope
        self._transport = transport
        self._resolver = resolver
        self._reader = reader
        self._limits = limits or CrawlLimits()
        self._egress = egress or EgressPolicy()
        self._sitemap_reader = sitemap_reader
        self._known = known
        self._cancelled = cancelled
        self._progress = progress
        self._clock = clock
        self._sleep = sleep
        self._now = now
        self._report = CrawlReport()
        self._frontier: deque[tuple[CrawlUrl, int]] = deque()
        self._seen: set[str] = set()
        self._content: set[str] = set()
        self._sitemaps: deque[CrawlUrl] = deque()
        self._sitemaps_seen: set[str] = set()
        self._robots: dict[str, RobotsRules] = {}
        self._last_request: dict[str, float] = {}
        self._failures: Counter[str] = Counter()
        self._abandoned: set[str] = set()
        self._deadline = 0.0
        self._started = False

    def run(self, seeds: Iterable[str],
            earlier: Progress | None = None) -> CrawlReport:
        """Crawl from ``seeds`` and whatever an ``earlier`` job left to do.

        An inadmissible seed fails before any request.
        """
        if self._started:
            raise RuntimeError("a Crawler runs one job")
        self._started = True
        if earlier is not None:
            self._continue(earlier)
        for seed in seeds:
            url = parse_url(seed)
            reason = self._scope.rejection(url)
            if reason:
                raise UrlRejected(reason)
            self._enqueue(url, 0)
        self._deadline = self._clock() + self._limits.max_seconds
        # Sitemaps fill in what links do not reach, so they wait for a free turn.
        while self._frontier or self._sitemaps:
            try:
                self._check_budgets()
                if self._frontier:
                    self._take_page()
                else:
                    self._take_sitemap()
            except _Stop as stop:
                self._report.stopped = str(stop)
                break
        self._report.pending = tuple((url.url, depth) for url, depth in self._frontier)
        self._report.pending_sitemaps = tuple(url.url for url in self._sitemaps)
        return self._report

    def _take_page(self) -> None:
        url, depth = self._frontier[0]
        try:
            self._visit(url, depth)
        except _Skip as skip:
            self._record(Outcome(url.url, depth, skip.reason, skip.status))
        self._frontier.popleft()

    def _take_sitemap(self) -> None:
        if len(self._report.sitemaps) >= self._limits.max_sitemaps:
            raise _Stop("sitemap_budget")
        url = self._sitemaps[0]
        try:
            self._read_sitemap(url)
        except (_Skip, ContentRejected) as error:
            self._report.sitemaps[url.url] = error.reason
        else:
            self._report.sitemaps[url.url] = "sitemap_read"
        self._progress(Outcome(url.url, 0, self._report.sitemaps[url.url]))
        self._sitemaps.popleft()

    def _continue(self, earlier: Progress) -> None:
        self._seen |= earlier.visited
        self._content |= earlier.content
        self._sitemaps_seen |= earlier.sitemaps
        for address, depth in earlier.pending:
            self._offer(parse_url(address), depth)
        for address in earlier.pending_sitemaps:
            self._offer_sitemap(parse_url(address))

    def _record(self, outcome: Outcome) -> None:
        self._report.outcomes.append(outcome)
        self._progress(outcome)

    def _offer(self, url: CrawlUrl, depth: int) -> None:
        """Queue a page found by the job, unless scope or depth rule it out."""
        reason = self._scope.rejection(url)
        if reason is None and depth > self._limits.max_depth:
            reason = "depth_limit"
        if reason:
            self._report.links_rejected[reason] += 1
        else:
            self._enqueue(url, depth)

    def _offer_sitemap(self, url: CrawlUrl) -> None:
        if (self._sitemap_reader is None or url.url in self._sitemaps_seen
                or not (self._limits.max_sitemaps and self._limits.max_depth)):
            return
        reason = self._scope.rejection(url, any_path=True)
        if reason is None and len(self._sitemaps) >= self._limits.max_frontier:
            reason = "frontier_full"
        if reason:
            self._report.links_rejected[f"sitemap_{reason}"] += 1
        else:
            self._sitemaps_seen.add(url.url)
            self._sitemaps.append(url)

    def _enqueue(self, url: CrawlUrl, depth: int) -> None:
        if url.url in self._seen:
            return
        if len(self._frontier) >= self._limits.max_frontier:
            self._report.links_rejected["frontier_full"] += 1
            return
        self._seen.add(url.url)
        self._frontier.append((url, depth))

    def _check_budgets(self) -> None:
        if self._cancelled():
            raise _Stop("cancelled")
        if self._clock() >= self._deadline:
            raise _Stop("time_budget")
        if len(self._report.pages) >= self._limits.max_pages:
            raise _Stop("page_budget")
        if self._report.requests >= self._limits.max_requests:
            raise _Stop("request_budget")

    def _wait_for_turn(self, host: str, delay: float) -> None:
        ready = self._last_request.get(host, float("-inf")) + delay
        if ready >= self._deadline:
            raise _Stop("time_budget")
        while (remaining := ready - self._clock()) > 0:
            self._sleep(min(remaining, 1.0))
            if self._cancelled():
                raise _Stop("cancelled")

    def _request(self, url: CrawlUrl, max_bytes: int, delay: float,
                 conditions: Mapping[str, str]) -> Response:
        """Make one admitted request, or raise ``_Skip`` or ``_Stop``."""
        if url.host in self._abandoned:
            raise _Skip("host_abandoned")
        self._wait_for_turn(url.host, delay)
        self._check_budgets()
        if self._report.received_bytes + max_bytes > self._limits.max_total_bytes:
            raise _Stop("byte_budget")
        self._report.requests += 1
        try:
            destination = self._egress.admit(url.host, url.port, self._resolver)
            response = self._transport.get(
                destination, url, {**REQUEST_HEADERS, **conditions}, max_bytes,
                min(self._limits.request_timeout, self._deadline - self._clock()))
            self._egress.verify_peer(destination, response.peer_address)
        except (EgressDenied, TransportError) as error:
            if error.reason == "body_too_large":
                self._report.received_bytes += max_bytes
                raise _Skip(error.reason) from None
            self._failures[url.host] += 1
            if self._failures[url.host] >= self._limits.max_host_failures:
                self._abandoned.add(url.host)
            raise _Skip(error.reason) from None
        finally:
            self._last_request[url.host] = self._clock()
        self._report.received_bytes += len(response.body)
        if len(response.body) > max_bytes:
            raise _Skip("body_too_large", response.status)
        self._failures[url.host] = 0
        if response.status in BACKOFF:
            self._abandoned.add(url.host)
            raise _Skip("host_backoff", response.status)
        return response

    def _rules_for(self, url: CrawlUrl) -> RobotsRules:
        if url.origin not in self._robots:
            rules = self._robots[url.origin] = self._fetch_rules(url)
            for address in rules.sitemaps:
                try:
                    self._offer_sitemap(parse_url(address))
                except UrlRejected as error:
                    self._report.links_rejected[f"sitemap_{error.reason}"] += 1
        return self._robots[url.origin]

    def _fetch_rules(self, url: CrawlUrl) -> RobotsRules:
        try:
            _, response, _ = self._follow(parse_url(f"{url.origin}/robots.txt"),
                                          MAX_ROBOTS_BYTES, any_path=True, rules=False)
            body = decode_body(response.body,
                               response.headers.get("content-encoding", ""),
                               MAX_ROBOTS_BYTES)
        except (_Skip, ContentRejected) as error:
            self._report.robots_failures[url.origin] = error.reason
            return DENY_ALL
        rules = rules_for_status(response.status, body)
        if rules.unavailable:
            self._report.robots_failures[url.origin] = f"status_{response.status}"
        return rules

    def _admit_page(self, url: CrawlUrl) -> float:
        """Return the delay to observe for ``url`` once robots rules allow it."""
        rules = self._rules_for(url)
        if rules.unavailable:
            raise _Skip("robots_unavailable")
        if not rules.allows(url):
            raise _Skip("robots_disallowed")
        delay = max(self._limits.min_delay, rules.crawl_delay)
        if delay > self._limits.max_crawl_delay:
            raise _Skip("crawl_delay_too_long")
        return delay

    def _follow(self, url: CrawlUrl, max_bytes: int, *, any_path: bool = False,
                rules: bool = True, refresh: bool = False,
                ) -> tuple[CrawlUrl, Response, Known | None]:
        """Request ``url`` and its redirects, admitting every hop afresh.

        With ``refresh`` a known page is requested only if it changed. What is
        known is returned when the final answer is that it did not.
        """
        visited: set[str] = set()
        for _ in range(self._limits.max_redirects + 1):
            if url.url in visited:
                raise _Skip("redirect_loop")
            visited.add(url.url)
            delay = self._admit_page(url) if rules else self._limits.min_delay
            known = self._known(url.url) if refresh else None
            conditions = known.conditions() if known else {}
            response = self._request(url, max_bytes, delay, conditions)
            if response.status not in REDIRECTS:
                same = response.status == 304 and conditions
                return url, response, known if same else None
            try:
                target = resolve_reference(url, response.headers.get("location", ""))
            except UrlRejected as error:
                raise _Skip(f"redirect_{error.reason}", response.status) from None
            if url.scheme == "https" and target.scheme == "http":
                raise _Skip("redirect_downgrade", response.status)
            reason = self._scope.rejection(target, any_path=any_path)
            if reason:
                raise _Skip(f"redirect_{reason}", response.status)
            url = target
        raise _Skip("too_many_redirects")

    def _visit(self, requested: CrawlUrl, depth: int) -> None:
        url, response, known = self._follow(requested, MAX_INPUT_BYTES, refresh=True)
        if response.status != 200 and known is None:
            raise _Skip("http_error", response.status)
        if url != requested:
            if url.url in self._seen:
                raise _Skip("duplicate_url", response.status)
            self._seen.add(url.url)
        if known is not None:
            self._keep_known(url, depth, known, response)
            return
        headers = response.headers
        try:
            html = html_as_utf8(
                decode_body(response.body, headers.get("content-encoding", ""),
                            MAX_INPUT_BYTES),
                headers.get("content-type", ""))
            document = self._reader(html, url, headers.get("x-robots-tag", ""),
                                    self._limits.max_links_per_page)
        except ContentRejected as error:
            raise _Skip(error.reason, response.status) from None
        self._report.links_rejected.update(document.rejected)
        for link in document.links:
            self._offer(link, depth + 1)
        extraction = document.extraction
        if extraction is None:
            raise _Skip(document.failure, response.status)
        if extraction.sha256 in self._content:
            raise _Skip("duplicate_content", response.status)
        self._content.add(extraction.sha256)
        self._report.pages.append(Page(
            url.url, requested.url, depth, self._timestamp(), extraction.sha256,
            document.title, extraction.text, extraction.engine, *version_marks(headers),
            tuple(dict.fromkeys(link.url for link in document.links))))
        self._record(Outcome(url.url, depth, "extracted", response.status))

    def _timestamp(self) -> str:
        return self._now().astimezone(UTC).isoformat(timespec="seconds")

    def _keep_known(self, url: CrawlUrl, depth: int, known: Known,
                    response: Response) -> None:
        """Go on from an unchanged page as if it had been read again."""
        asked = PageLinks()
        asked.apply(response.headers.get("x-robots-tag", ""))
        if asked.follow:
            for link in known.links[:self._limits.max_links_per_page]:
                self._offer(parse_url(link), depth + 1)
        if not asked.index:
            raise _Skip("noindex", response.status)
        if known.sha256 in self._content:
            raise _Skip("duplicate_content", response.status)
        self._content.add(known.sha256)
        self._report.unchanged.append(Unchanged(url.url, known.sha256, self._timestamp()))
        self._record(Outcome(url.url, depth, "unchanged", response.status))

    def _read_sitemap(self, requested: CrawlUrl) -> None:
        """Queue the pages of a sitemap as if the start page linked to them."""
        left = self._limits.max_total_bytes - self._report.received_bytes
        url, response, _ = self._follow(requested, max(1, min(MAX_SITEMAP_BYTES, left)),
                                        any_path=True)
        if response.status != 200:
            raise _Skip("http_error", response.status)
        body = decode_body(response.body, response.headers.get("content-encoding", ""),
                           MAX_SITEMAP_BYTES)
        found = self._sitemap_reader(body, url, MAX_SITEMAP_URLS)
        self._report.links_rejected.update(found.rejected)
        for nested in found.nested:
            self._offer_sitemap(nested)
        for page in found.pages:
            self._offer(page, 1)
