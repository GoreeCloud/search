"""Bounded decoding of untrusted response bodies. Performs no I/O."""
from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field

from lxml import etree

from crawling.urls import CrawlUrl, UrlRejected, resolve_reference

MAX_TITLE_CHARS = 300
HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
ROBOT_NAMES = frozenset({"robots", "goreecloudsearch"})

_CHARSETS = {
    "utf-8": "utf-8", "utf8": "utf-8", "us-ascii": "ascii", "ascii": "ascii",
    # Browsers read both labels as windows-1252 (WHATWG Encoding).
    "iso-8859-1": "cp1252", "latin1": "cp1252", "windows-1252": "cp1252",
}
_CHARSET = re.compile(r"""charset\s*=\s*["']?([A-Za-z0-9_-]+)""", re.IGNORECASE)
_DIRECTIVE = re.compile(r"\b(noindex|nofollow|none)\b")


class ContentRejected(ValueError):
    """The body is not admissible; ``reason`` is a stable code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def decode_body(body: bytes, encoding: str, max_bytes: int) -> bytes:
    """Undo one content coding without ever producing over ``max_bytes``."""
    coding = encoding.strip().lower()
    if coding in ("", "identity"):
        if len(body) > max_bytes:
            raise ContentRejected("body_too_large")
        return body
    if coding not in ("gzip", "x-gzip"):
        raise ContentRejected("unsupported_encoding")
    stream = zlib.decompressobj(wbits=31)
    try:
        decoded = stream.decompress(body, max_bytes + 1)
    except zlib.error:
        raise ContentRejected("invalid_encoding") from None
    if len(decoded) > max_bytes:
        raise ContentRejected("body_too_large")
    if not stream.eof or stream.unused_data:
        raise ContentRejected("invalid_encoding")
    return decoded


def html_as_utf8(body: bytes, content_type: str) -> bytes:
    """Check the media type and return strictly transcoded UTF-8 HTML."""
    if content_type.partition(";")[0].strip().lower() not in HTML_TYPES:
        raise ContentRejected("unsupported_media_type")
    declared = _CHARSET.search(content_type)
    charset = _CHARSETS.get(declared[1].lower()) if declared else "utf-8"
    if charset is None:
        raise ContentRejected("unsupported_charset")
    try:
        text = body.decode(charset, errors="strict").removeprefix("\ufeff")
    except UnicodeDecodeError:
        raise ContentRejected("invalid_charset") from None
    if not text.strip():
        raise ContentRejected("empty_body")
    if "\x00" in text:
        raise ContentRejected("invalid_charset")
    return text.encode("utf-8")


def clean_title(raw: str) -> str:
    """Return one printable line of bounded length."""
    visible = "".join(char if char.isprintable() else " " for char in raw)
    return " ".join(visible.split())[:MAX_TITLE_CHARS].rstrip()


@dataclass(slots=True)
class PageLinks:
    """The title of a page, what it asks of crawlers and the links it offers."""
    title: str = ""
    index: bool = True
    follow: bool = True
    links: list[CrawlUrl] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)

    def apply(self, directives: str) -> None:
        # Directives addressed to other crawlers are honored as well: header
        # lists are ambiguous once joined, and stricter is always acceptable.
        found = set(_DIRECTIVE.findall(directives.lower()))
        self.index = self.index and not found & {"noindex", "none"}
        self.follow = self.follow and not found & {"nofollow", "none"}


def read_page(html: bytes, base: CrawlUrl, robots_header: str,
              max_links: int) -> PageLinks:
    """Read crawler directives and at most ``max_links`` followable links."""
    page = PageLinks()
    page.apply(robots_header)
    parser = etree.HTMLParser(encoding="utf-8", no_network=True,
                              remove_comments=True, remove_pis=True)
    try:
        root = etree.fromstring(html, parser)
    except etree.XMLSyntaxError:
        root = None
    if root is None:
        raise ContentRejected("unparseable_html")
    title = root.find("head/title")
    if title is not None:
        page.title = clean_title("".join(title.itertext()))
    for meta in root.iter("meta"):
        if meta.get("name", "").strip().lower() in ROBOT_NAMES:
            page.apply(meta.get("content", ""))
    if not page.follow:
        return page
    declared_base = root.find(".//base[@href]")
    if declared_base is not None:
        try:
            base = resolve_reference(base, declared_base.get("href"))
        except UrlRejected as error:
            page.rejected.append(error.reason)
            return page
    for examined, anchor in enumerate(root.iter("a")):
        if examined >= max_links:
            page.rejected.append("link_limit")
            break
        href = anchor.get("href")
        if href is None or "nofollow" in anchor.get("rel", "").lower().split():
            continue
        try:
            page.links.append(resolve_reference(base, href))
        except UrlRejected as error:
            page.rejected.append(error.reason)
    return page
