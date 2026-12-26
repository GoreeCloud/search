"""Read the answer of a web search service as untrusted data.

The service passes on what other engines and websites say, so nothing in its
answer is taken over unchecked: addresses pass the same strict parser as crawls,
and texts become single printable lines.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from itertools import zip_longest
from typing import Any

from crawling.content import clean_title
from crawling.urls import UrlRejected, parse_url

MAX_RESULTS = 100
MAX_EXCERPT_CHARS = 500
MAX_NAMES = 50
# What the service says about an engine that did not answer, and how people read it.
REFUSALS = ("asked too often", "wants proof of a person", "refuses this server")
PAUSED = ", paused for now"
SLOW = "too slow"
LEFT_OUT = "left out for now after a refusal"
UNUSABLE = "its answer could not be used"
# So many results without a usable address are no accident.
_TOO_MANY_BAD = 3
_REASONS = (*zip(("too many requests", "captcha", "access denied"), REFUSALS, strict=True),
            ("timeout", SLOW))
_MOMENT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9:.]{5,15}(?:Z|[+-][0-9:]{4,6})?)?")


class ProviderError(Exception):
    """The web could not be searched; ``reason`` is a stable code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class WebHit:
    url: str
    title: str
    excerpt: str
    published_at: str | None
    engines: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WebAnswer:
    """The results in order, and the engines that did not answer."""
    hits: tuple[WebHit, ...] = ()
    silent: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()  # For each silent engine; empty when unknown.
    left_out: tuple[str, ...] = ()  # Engines that Search did not ask this time.
    unusable: tuple[str, ...] = ()  # Engines whose results all had unusable addresses.


def _reason(value: Any) -> str:
    """Turn what the service says into known words; anything else is not repeated."""
    said = _line(value, 200).lower()
    known = next((words for sign, words in _REASONS if sign in said), "")
    return f"{known}{PAUSED}" if known and said.startswith("suspended") else known


def explain_silent(silent: tuple[str, ...], reasons: tuple[str, ...]) -> list[str]:
    """Name the engines that did not answer, with the reason where it is known."""
    return [f"{name} ({reason})" if reason else name
            for name, reason in zip_longest(silent, reasons[:len(silent)], fillvalue="")]


def _line(value: Any, limit: int) -> str:
    """Return one printable line; anything but text is empty."""
    if type(value) is not str:
        return ""
    # Lone surrogates, which JSON may carry, are not printable either.
    line = " ".join("".join(char if char.isprintable() else " "
                            for char in value[:4 * limit]).split())
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "\u2026"


def _names(values: Any) -> tuple[str, ...]:
    names = (_line(value, 60) for value in values[:MAX_NAMES]) if type(values) is list else ()
    return tuple(dict.fromkeys(name for name in names if name))


def _hit(entry: Any) -> WebHit | None:
    if type(entry) is not dict:
        return None
    try:
        url = parse_url(entry.get("url")).url
    except UrlRejected:
        return None
    moment = entry.get("publishedDate")
    known = type(moment) is str and _MOMENT.fullmatch(moment)
    return WebHit(url, clean_title(_line(entry.get("title"), 300)),
                  _line(entry.get("content"), MAX_EXCERPT_CHARS), moment if known else None,
                  _names(entry.get("engines")))


def read_answer(body: bytes) -> WebAnswer:
    """Read a SearXNG answer, or raise :class:`ProviderError`."""
    try:
        answer = json.loads(body.decode("utf-8"))
        results, silent = answer["results"], answer.get("unresponsive_engines", [])
        if type(results) is not list or type(silent) is not list:
            raise ValueError("unexpected shape")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise ProviderError("unexpected_answer") from None
    hits, bad, good = {}, Counter(), set()
    for entry in results[:MAX_RESULTS]:
        if (hit := _hit(entry)) is not None:
            hits.setdefault(hit.url, hit)
            good.update(hit.engines)
        elif type(entry) is dict:
            bad.update(_names(entry.get("engines")))
    pairs = [item if type(item) is list and item else [item] for item in silent[:MAX_NAMES]]
    names = _names([pair[0] for pair in pairs])
    said = {_line(pair[0], 60): pair[1] for pair in reversed(pairs) if len(pair) > 1}
    return WebAnswer(tuple(hits.values()), names, tuple(_reason(said.get(name)) for name in names),
                     unusable=tuple(name for name, times in bad.items()
                                    if times >= _TOO_MANY_BAD and name not in good))
