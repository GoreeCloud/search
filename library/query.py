"""Turn what a person types into a safe full-text expression.

Words must all appear. ``"quoted words"`` must appear together, ``-word``
excludes, and ``word*`` matches beginnings. Everything else is ordinary text:
each term is quoted, so no input can reach the expression language.
"""
from __future__ import annotations

import re

MAX_QUERY_CHARS = 512
MAX_TERMS = 32

_TERM = re.compile(r'(-?)(?:"([^"]*)"?|([^\s"]+))')


class InvalidQuery(ValueError):
    """The query cannot be searched; the message is meant for the person."""


def to_expression(query: str) -> str:
    """Return an FTS5 expression, or raise :class:`InvalidQuery`."""
    if len(query) > MAX_QUERY_CHARS:
        raise InvalidQuery(f"Use at most {MAX_QUERY_CHARS} characters.")
    wanted: list[str] = []
    excluded: list[str] = []
    for minus, phrase, word in _TERM.findall(query):
        term = phrase or word
        if not any(char.isalnum() for char in term):
            continue
        prefix = "*" if word.endswith("*") else ""
        # A term never holds a quotation mark, so it cannot end its own quotes.
        quoted = '"' + term.replace("\x00", " ") + '"' + prefix
        (excluded if minus else wanted).append(quoted)
    if len(wanted) + len(excluded) > MAX_TERMS:
        raise InvalidQuery(f"Use at most {MAX_TERMS} words.")
    if not wanted:
        raise InvalidQuery("Enter at least one word to find.")
    expression = " AND ".join(wanted)
    return f"({expression}) NOT ({' OR '.join(excluded)})" if excluded else expression
