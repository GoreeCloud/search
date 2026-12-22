"""Turn one admitted HTML document into links and plain text.

``read_document`` parses in the calling process, so only the sandboxed worker
and tests may call it. A crawler receives its reader as an argument.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from adapters.extraction import Extraction, extract_html
from crawling.content import read_page
from crawling.urls import CrawlUrl


@dataclass(frozen=True, slots=True)
class Document:
    """``failure`` says why there is no extraction and is empty otherwise."""
    index: bool
    links: tuple[CrawlUrl, ...] = ()
    rejected: tuple[str, ...] = ()
    extraction: Extraction | None = None
    failure: str = ""
    title: str = ""


class DocumentReader(Protocol):
    def __call__(self, html: bytes, base: CrawlUrl, robots_header: str,
                 max_links: int) -> Document:
        """Read UTF-8 HTML, or raise ``crawling.content.ContentRejected``."""


def read_document(html: bytes, base: CrawlUrl, robots_header: str,
                  max_links: int) -> Document:
    page = read_page(html, base, robots_header, max_links)
    extraction, failure = None, ""
    if not page.index:
        failure = "noindex"
    else:
        try:
            extraction = extract_html(html)
        except Exception:  # noqa: BLE001 - hostile markup must not end the job
            failure = "extraction_failed"
        else:
            failure = "" if extraction else "no_text"
    return Document(page.index, tuple(page.links), tuple(page.rejected),
                    extraction, failure, page.title)
