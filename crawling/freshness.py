"""Ask a site for a page only if it changed since it was last kept (RFC 9110).

The two values below come from the site and are sent back to it, so only their
exact standard forms are ever kept or sent.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

_ETAG = re.compile(r'(?:W/)?"[\x21\x23-\x7e]{1,200}"')
_DATE = re.compile(
    r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), [0-9]{2} "
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
    r"[0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT")


@dataclass(frozen=True, slots=True)
class Known:
    """What is kept about a page: its content hash, version marks and links."""
    sha256: str
    etag: str = ""
    modified: str = ""
    links: tuple[str, ...] = ()

    def conditions(self) -> dict[str, str]:
        """Return the request header that asks for changes only, if there is one."""
        etag, modified = version_marks({"etag": self.etag, "last-modified": self.modified})
        if etag:
            return {"if-none-match": etag}
        return {"if-modified-since": modified} if modified else {}


def version_marks(headers: Mapping[str, str]) -> tuple[str, str]:
    """Return the usable ``ETag`` and ``Last-Modified`` values, or empty text."""
    etag, modified = headers.get("etag", ""), headers.get("last-modified", "")
    return (etag if _ETAG.fullmatch(etag) else "",
            modified if _DATE.fullmatch(modified) else "")
