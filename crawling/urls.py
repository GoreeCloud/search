"""Strict URL admission and canonicalization. Performs no I/O.

Anything ambiguous is rejected rather than repaired, so that the component
that decides and the component that connects can never read a URL differently.
Rejections carry a reason code only; the URL itself is never put in an error.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote, urljoin, urlsplit

MAX_URL_LENGTH = 2048
DEFAULT_PORTS = {"http": 80, "https": 443}

# Names that never denote a public website (RFC 6761/6762/7686/8375/9476 and
# suffixes in common private use).
SPECIAL_USE_SUFFIXES = frozenset({
    "alt", "corp", "example", "home", "home.arpa", "internal", "intranet",
    "invalid", "lan", "local", "localdomain", "localhost", "onion", "private",
    "test",
})

_SCHEME = re.compile(r"https?://", re.IGNORECASE)
_FORBIDDEN = re.compile(r"[\x00-\x20\x7f\\]")
_AUTHORITY = re.compile(r"([A-Za-z0-9.-]+)(?::([0-9]{1,5}))?")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_NUMERIC_LABEL = re.compile(r"[0-9]+|0x[0-9a-f]*")
_PERCENT = re.compile(r"%([0-9A-Fa-f]{2})?")
_UNRESERVED = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_KEEP = "%/:?[]@!$&'()*+,;=~"


class UrlRejected(ValueError):
    """The URL is not admissible; ``reason`` is a stable code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class CrawlUrl:
    """A canonical absolute HTTP(S) URL. Build it with :func:`parse_url`."""
    scheme: str
    host: str
    port: int
    path: str
    query: str

    @property
    def origin(self) -> str:
        suffix = "" if self.port == DEFAULT_PORTS[self.scheme] else f":{self.port}"
        return f"{self.scheme}://{self.host}{suffix}"

    @property
    def target(self) -> str:
        return f"{self.path}?{self.query}" if self.query else self.path

    @property
    def url(self) -> str:
        return self.origin + self.target


def validate_host(host: str) -> str:
    """Return a canonical public DNS name, or raise :class:`UrlRejected`."""
    name = host.lower().removesuffix(".")
    labels = name.split(".")
    if len(name) > 253 or not all(_LABEL.fullmatch(label) for label in labels):
        raise UrlRejected("invalid_host")
    # URL parsers read a trailing numeric label as IPv4 in many spellings
    # (127.1, 2130706433, 0x7f.1, 0177.0.0.1), so none of them is accepted.
    if _NUMERIC_LABEL.fullmatch(labels[-1]):
        raise UrlRejected("ip_literal_host")
    if any(".".join(labels[i:]) in SPECIAL_USE_SUFFIXES for i in range(len(labels))):
        raise UrlRejected("special_use_host")
    if len(labels) < 2:
        raise UrlRejected("single_label_host")
    return name


def _canonical_escape(match: re.Match[str]) -> str:
    if match[1] is None:
        raise UrlRejected("invalid_percent_encoding")
    char = chr(int(match[1], 16))
    return char if char in _UNRESERVED else f"%{match[1].upper()}"


def _normalize(component: str) -> str:
    try:
        encoded = quote(component, safe=_KEEP, errors="strict")
    except UnicodeEncodeError:
        raise UrlRejected("malformed") from None
    return _PERCENT.sub(_canonical_escape, encoded)


def _remove_dot_segments(path: str) -> str:
    kept: list[str] = []
    segments = path.split("/")[1:]
    for index, segment in enumerate(segments):
        if segment not in (".", ".."):
            kept.append(segment)
            continue
        if segment == ".." and kept:
            kept.pop()
        if index == len(segments) - 1:
            kept.append("")
    return "/" + "/".join(kept)


def parse_url(raw: str) -> CrawlUrl:
    """Parse an absolute URL strictly. The fragment is discarded."""
    if type(raw) is not str:
        raise UrlRejected("invalid_type")
    if len(raw) > MAX_URL_LENGTH:
        raise UrlRejected("too_long")
    if _FORBIDDEN.search(raw):
        raise UrlRejected("forbidden_character")
    if not _SCHEME.match(raw):
        raise UrlRejected("unsupported_scheme")
    try:
        parts = urlsplit(raw)
    except ValueError:
        raise UrlRejected("malformed") from None
    if "@" in parts.netloc:
        raise UrlRejected("userinfo_present")
    if parts.netloc.startswith("["):
        raise UrlRejected("ip_literal_host")
    authority = _AUTHORITY.fullmatch(parts.netloc)
    if authority is None:
        raise UrlRejected("invalid_host")
    scheme = parts.scheme.lower()
    host = validate_host(authority[1])
    port = int(authority[2]) if authority[2] else DEFAULT_PORTS[scheme]
    if not 0 < port < 65536:
        raise UrlRejected("invalid_port")
    result = CrawlUrl(scheme, host, port,
                      _remove_dot_segments(_normalize(parts.path or "/")),
                      _normalize(parts.query))
    if len(result.url) > MAX_URL_LENGTH:
        raise UrlRejected("too_long")
    return result


def resolve_reference(base: CrawlUrl, reference: str) -> CrawlUrl:
    """Resolve an untrusted link or ``Location`` value against ``base``."""
    if type(reference) is not str:
        raise UrlRejected("invalid_type")
    if len(reference) > MAX_URL_LENGTH:
        raise UrlRejected("too_long")
    cleaned = reference.strip(" \t\r\n\f").replace(" ", "%20")
    if _FORBIDDEN.search(cleaned):
        raise UrlRejected("forbidden_character")
    try:
        joined = urljoin(base.url, cleaned)
    except ValueError:
        raise UrlRejected("malformed") from None
    return parse_url(joined)
