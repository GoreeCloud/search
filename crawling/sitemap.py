"""Read the addresses in a sitemap (sitemaps.org XML, gzip or plain text).

``read_sitemap`` parses in the calling process, so only the sandboxed worker
and tests may call it. A crawler receives its reader as an argument.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from lxml import etree

from crawling.content import ContentRejected, decode_body
from crawling.urls import CrawlUrl, UrlRejected, resolve_reference

MAX_SITEMAP_BYTES = 4 * 1024 * 1024
MAX_SITEMAP_URLS = 20_000
_GZIP = b"\x1f\x8b"
# A frequent mistake that would otherwise change the address after it.
_BARE_AMPERSAND = re.compile(rb"&(?!#?[A-Za-z0-9]{1,10};)")


@dataclass(frozen=True, slots=True)
class Sitemap:
    """Pages, or further sitemaps, and why other entries were left out."""
    pages: tuple[CrawlUrl, ...] = ()
    nested: tuple[CrawlUrl, ...] = ()
    rejected: Mapping[str, int] = field(default_factory=dict)


class SitemapReader(Protocol):
    def __call__(self, body: bytes, base: CrawlUrl, max_urls: int) -> Sitemap:
        """Read a sitemap, or raise ``crawling.content.ContentRejected``."""


def _name(element: etree._Element) -> str:
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


def _xml_entries(root: etree._Element) -> Iterator[str]:
    for entry in root:
        for part in entry:
            if _name(part) == "loc":
                yield part.text or ""
                break


def read_sitemap(body: bytes, base: CrawlUrl, max_urls: int) -> Sitemap:
    if body.startswith(_GZIP):
        body = decode_body(body, "gzip", MAX_SITEMAP_BYTES)
    kind = "urlset"
    markup = body.removeprefix(b"\xef\xbb\xbf").lstrip()
    if markup.startswith(b"<"):
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                                 huge_tree=False, recover=True, remove_comments=True,
                                 remove_pis=True)
        try:
            root = etree.fromstring(_BARE_AMPERSAND.sub(b"&amp;", markup), parser)
        except (etree.XMLSyntaxError, ValueError):
            root = None
        kind = "" if root is None else _name(root)
        if kind not in ("urlset", "sitemapindex"):
            raise ContentRejected("not_a_sitemap")
        entries = _xml_entries(root)
    else:
        try:
            entries = (line for line in body.decode("utf-8-sig").splitlines() if line.strip())
        except UnicodeDecodeError:
            raise ContentRejected("not_a_sitemap") from None
    found: dict[CrawlUrl, None] = {}
    rejected: Counter[str] = Counter()
    for examined, entry in enumerate(entries):
        if examined >= max_urls:
            rejected["sitemap_url_limit"] += 1
            break
        try:
            found[resolve_reference(base, entry)] = None
        except UrlRejected as error:
            rejected[error.reason] += 1
    urls = tuple(found)
    return (Sitemap(nested=urls, rejected=dict(rejected)) if kind == "sitemapindex"
            else Sitemap(pages=urls, rejected=dict(rejected)))
