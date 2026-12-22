"""Documents as a collection keeps them, and strict reading of crawl reports."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from adapters.extraction import MAX_OUTPUT_CHARS
from crawling.content import MAX_TITLE_CHARS
from crawling.urls import parse_url

REPORT_SCHEMA = "goreecloud.search.crawl-report/1"
MAX_REPORT_BYTES = 512 * 1024 * 1024
_SHA256 = re.compile(r"[0-9a-f]{64}")
_GONE = frozenset({404, 410})


def _time(value: str) -> str:
    """Return a timestamp in UTC, so that stored times compare as text."""
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError("a time has no zone")
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _text(value: str, limit: int) -> str:
    if type(value) is not str or len(value) > limit:
        raise ValueError("a text field is too long or not text")
    value.encode("utf-8")
    return value


@dataclass(frozen=True, slots=True)
class Record:
    """One retrieved document. Creating it validates every field."""
    url: str
    title: str
    text: str
    sha256: str
    engine: str
    fetched_at: str

    def __post_init__(self) -> None:
        if parse_url(self.url).url != self.url:
            raise ValueError("a URL is not canonical")
        _text(self.title, MAX_TITLE_CHARS)
        _text(self.engine, 100)
        if not _text(self.text, MAX_OUTPUT_CHARS):
            raise ValueError("a document has no text")
        if not _SHA256.fullmatch(self.sha256):
            raise ValueError("a content hash is malformed")
        if _time(self.fetched_at) != self.fetched_at:
            raise ValueError("a time is not in canonical UTC form")


@dataclass(frozen=True, slots=True)
class Harvest:
    """What a crawl adds to a collection, and what it says to forget."""
    records: tuple[Record, ...]
    withdrawn: tuple[str, ...]
    as_of: str


def read_report(path: Path) -> Harvest:
    """Read a report of ``cli.crawl``; raise ``ValueError`` if it is not one."""
    with path.open("rb") as file:
        raw = file.read(MAX_REPORT_BYTES + 1)
    if len(raw) > MAX_REPORT_BYTES:
        raise ValueError("the report is too large")
    try:
        return to_harvest(json.loads(raw))
    except RecursionError:
        raise ValueError("the report is damaged") from None


def to_harvest(report: Any) -> Harvest:
    """Validate a report and return what it adds and withdraws.

    A page that is gone or that now asks not to be indexed is withdrawn.
    """
    try:
        if report["schema"] != REPORT_SCHEMA:
            raise ValueError("the report has another format")
        records = tuple(
            Record(page["url"], page.get("title", ""), page["text"], page["sha256"],
                   page["engine"], _time(page["fetched_at"]))
            for page in report["pages"])
        withdrawn = tuple(
            parse_url(outcome["url"]).url for outcome in report["outcomes"]
            if outcome["reason"] == "noindex" or outcome["status"] in _GONE)
        return Harvest(records, withdrawn, _time(report["finished_at"]))
    except (KeyError, TypeError, AttributeError):
        raise ValueError("the report is damaged") from None
