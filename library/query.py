"""Turn what a person types into a safe full-text expression.

Words must all appear, except small ones such as "how" and "the", which say
nothing about a page. They count again in quotation marks, in capitals (``WHO``)
and when there is nothing else to look for. ``"quoted words"`` must appear together, ``-word``
excludes, and ``word*`` matches beginnings. Everything else is ordinary text:
each term is quoted, so no input can reach the expression language.
"""
from __future__ import annotations

import re

MAX_QUERY_CHARS = 512
MAX_TERMS = 32

# English words that people put into questions and that good answers often lack.
SMALL_WORDS = frozenset({
    "a", "an", "and", "are", "at", "be", "by", "can", "did", "do", "does", "for", "from", "had",
    "has", "have", "how", "i", "in", "is", "me", "my", "of", "on", "or", "our", "should", "that",
    "the", "their", "these", "this", "those", "to", "was", "we", "were", "what", "what's", "when",
    "where", "which", "who", "why", "will", "with", "would", "you", "your"})

_TERM = re.compile(r'(-?)(?:"([^"]*)"?|([^\s"]+))')


class InvalidQuery(ValueError):
    """The query cannot be searched; the message is meant for the person."""


def to_expression(query: str) -> str:
    """Return an FTS5 expression, or raise :class:`InvalidQuery`."""
    if len(query) > MAX_QUERY_CHARS:
        raise InvalidQuery(f"Use at most {MAX_QUERY_CHARS} characters.")
    wanted: list[str] = []
    small: list[str] = []
    excluded: list[str] = []
    for minus, phrase, word in _TERM.findall(query):
        term = phrase or word
        if not any(char.isalnum() for char in term):
            continue
        prefix = "*" if word.endswith("*") else ""
        # A term never holds a quotation mark, so it cannot end its own quotes.
        quoted = '"' + term.replace("\x00", " ") + '"' + prefix
        spelled = word.strip(".,;:!?").replace("\u2019", "'")
        is_small = spelled.lower() in SMALL_WORDS and (len(spelled) == 1 or not spelled.isupper())
        (excluded if minus else small if is_small else wanted).append(quoted)
    wanted = wanted or small
    if len(wanted) + len(excluded) > MAX_TERMS:
        raise InvalidQuery(f"Use at most {MAX_TERMS} words.")
    if not wanted:
        raise InvalidQuery("Enter at least one word to find.")
    expression = " AND ".join(wanted)
    return f"({expression}) NOT ({' OR '.join(excluded)})" if excluded else expression
