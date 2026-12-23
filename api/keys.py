"""Local API keys. Each names the collections it may read.

A key is 256 random bits, so an ordinary SHA-256 hash is enough to recognize it
without keeping it. These keys stand in until GoreeCloud Identity is integrated.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

SCHEMA = "goreecloud.search.api-keys/1"
PREFIX = "gcs_"
_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_HASH = re.compile(r"[0-9a-f]{64}")


class KeysError(Exception):
    """The keys cannot do this; the message is meant for the person."""


@dataclass(frozen=True, slots=True)
class Access:
    """Who is asking, and which collections they may read or crawl into."""
    name: str
    collections: frozenset[str]
    web: bool = False
    crawl: frozenset[str] = frozenset()


def _hash(key: str) -> str:
    return sha256(key.encode("utf-8", "surrogatepass")).hexdigest()


class KeyFile:
    """A private file of key hashes, read afresh for every question."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _read(self) -> dict[str, Any]:
        try:
            content = json.loads(self._path.read_text(encoding="utf-8"))
            if content["schema"] != SCHEMA:
                raise ValueError("it has another format")
            for name, entry in content["keys"].items():
                lists = (entry["collections"], entry.get("crawl", []))
                if not (_NAME.fullmatch(name) and _HASH.fullmatch(entry["sha256"])
                        and type(entry.get("web", False)) is bool
                        and all(type(chosen) is list for chosen in lists)
                        and all(type(item) is str for chosen in lists for item in chosen)):
                    raise ValueError("it is damaged")
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError, AttributeError,
                RecursionError) as error:
            raise KeysError(f"{self._path} cannot be used: {error}") from None
        return content["keys"]

    def _write(self, keys: dict[str, Any]) -> None:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self._path.parent,
                                         prefix=f".{self._path.name}.", delete=False) as file:
            json.dump({"schema": SCHEMA, "keys": keys}, file, indent=1)
        os.replace(file.name, self._path)

    def entries(self) -> list[tuple[Access, str]]:
        """Return what every key may do, and when it was made."""
        return [(self._access(name, entry), entry.get("added_at", ""))
                for name, entry in sorted(self._read().items())]

    @staticmethod
    def _access(name: str, entry: dict[str, Any]) -> Access:
        return Access(name, frozenset(entry["collections"]), entry.get("web", False),
                      frozenset(entry.get("crawl", [])))

    def add(self, name: str, collections: Iterable[str], *, web: bool = False,
            crawl: Iterable[str] = ()) -> str:
        """Make a key and return it. It cannot be shown again."""
        keys = self._read()
        if not _NAME.fullmatch(name):
            raise KeysError("A key name uses a-z, 0-9 and inner hyphens.")
        if name in keys:
            raise KeysError(f"There is a key named {name}. Remove it first.")
        key = PREFIX + secrets.token_urlsafe(32)
        keys[name] = {"sha256": _hash(key), "collections": sorted(set(collections)), "web": web,
                      "crawl": sorted(set(crawl)),
                      "added_at": datetime.now(UTC).isoformat(timespec="seconds")}
        self._write(keys)
        return key

    def remove(self, name: str) -> None:
        keys = self._read()
        if name not in keys:
            raise KeysError(f"There is no key named {name}.")
        del keys[name]
        self._write(keys)

    def recognize(self, key: str) -> Access | None:
        """Return what ``key`` may do, or ``None`` if it is not one of ours."""
        given, found = _hash(key), None
        for name, entry in self._read().items():
            if hmac.compare_digest(given, entry["sha256"]):
                found = self._access(name, entry)
        return found
