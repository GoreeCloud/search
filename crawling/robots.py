"""robots.txt decisions (RFC 9309) over the Protego parser. Performs no I/O.

Protego decides rule matching. This adapter bounds the work a hostile file can
cause and chooses the stricter reading wherever the RFC leaves room.
"""
from __future__ import annotations

from dataclasses import dataclass

from protego import Protego

from crawling.urls import CrawlUrl

PRODUCT_TOKEN = "GoreeCloudSearch"
MAX_ROBOTS_BYTES = 512_000
# Upper bound on user-agent lines times total lines, so that parsing cost stays
# predictable for any accepted file.
MAX_PARSE_WORK = 500_000
MAX_SITEMAPS_NAMED = 1_000


@dataclass(frozen=True, slots=True)
class RobotsRules:
    """Rules for one origin. ``parser`` is absent for a uniform answer."""
    parser: Protego | None
    default: bool

    @property
    def unavailable(self) -> bool:
        return self.parser is None and not self.default

    def allows(self, url: CrawlUrl) -> bool:
        if self.parser is None:
            return self.default
        return self.parser.can_fetch(url.url, PRODUCT_TOKEN)

    @property
    def crawl_delay(self) -> float:
        if self.parser is None:
            return 0.0
        return self.parser.crawl_delay(PRODUCT_TOKEN) or 0.0

    @property
    def sitemaps(self) -> tuple[str, ...]:
        """The sitemap addresses in the file, as written."""
        if self.parser is None:
            return ()
        return tuple(self.parser.sitemaps)[:MAX_SITEMAPS_NAMED]


ALLOW_ALL = RobotsRules(None, True)
DENY_ALL = RobotsRules(None, False)


def parse_robots(body: bytes) -> RobotsRules:
    """Parse a retrieved file; one too large to read whole denies everything."""
    if len(body) > MAX_ROBOTS_BYTES:
        return DENY_ALL
    text = body.decode("utf-8", errors="replace").removeprefix("\ufeff")
    lines = text.splitlines()
    agents = sum(line.lstrip().lower().startswith("user") for line in lines)
    if agents * len(lines) > MAX_PARSE_WORK:
        return DENY_ALL
    return RobotsRules(Protego.parse(text), True)


def rules_for_status(status: int, body: bytes) -> RobotsRules:
    """Map a final robots.txt response to rules.

    RFC 9309 treats every 4xx as "no rules". Here 401, 403 and 429 deny
    instead, because they express an access restriction, not an absent file.
    """
    if 200 <= status < 300:
        return parse_robots(body)
    if 400 <= status < 500 and status not in (401, 403, 429):
        return ALLOW_ALL
    return DENY_ALL
