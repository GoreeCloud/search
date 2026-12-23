"""Combine results of the web and of collections into one list."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from federation.answer import WebHit
from library.store import Hit

# The usual constant of reciprocal rank fusion (Cormack et al., 2009). It keeps
# the first place of one list from outweighing agreement between lists.
_SMOOTHING = 60


@dataclass(frozen=True, slots=True)
class Source:
    """Where a result was found: a ``collection`` or the ``web``."""
    kind: str
    name: str
    document: int | None = None


@dataclass(slots=True)
class Found:
    url: str
    title: str
    excerpt: str
    published_at: str | None
    sources: list[Source]
    score: float


def _same_page(url: str) -> str:
    """Return what equal pages have in common."""
    return url.partition("://")[2].removeprefix("www.").rstrip("/")


def combine(collections: Iterable[tuple[str, Iterable[Hit]]],
            web: Iterable[WebHit]) -> list[Found]:
    """Return every page once, the best first.

    Only positions count, because the scores of different indexes cannot be
    compared. Equal results give equal lists: own pages come first among equals.
    """
    found: dict[str, Found] = {}

    def add(position: int, page: Found) -> None:
        kept = found.setdefault(_same_page(page.url), page)
        if kept is not page:
            kept.sources += [item for item in page.sources if item not in kept.sources]
            kept.published_at = kept.published_at or page.published_at
        kept.score += 1 / (_SMOOTHING + position)

    for name, hits in collections:
        for position, hit in enumerate(hits, 1):
            add(position, Found(hit.url, hit.title, hit.excerpt, None,
                                [Source("collection", name, hit.id)], 0.0))
    for position, hit in enumerate(web, 1):
        add(position, Found(hit.url, hit.title, hit.excerpt, hit.published_at,
                            [Source("web", engine) for engine in hit.engines or ("unknown",)],
                            0.0))
    return sorted(found.values(), key=lambda page: -page.score)
