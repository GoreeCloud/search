"""Remember which introduction and tips an account has seen, and nothing else.

This only serves convenience, so it never stands in the way: when the file
cannot be used, everything counts as seen.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from threading import Lock

SCHEMA = "goreecloud.search.seen/1"
INTRODUCTION, RESULTS, WEBSITES = "introduction", "results", "websites"
NAMES = frozenset({INTRODUCTION, RESULTS, WEBSITES})


class Seen:
    """A private file with names from ``NAMES`` for each account."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()
        self._unsaved: dict[str, set[str]] = {}

    def _read(self) -> dict[str, list[str]]:
        try:
            content = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        accounts = content["accounts"] if content["schema"] == SCHEMA else None
        if type(accounts) is not dict or not all(
                type(names) is list and NAMES.issuperset(names) for names in accounts.values()):
            raise ValueError("the file is damaged")
        return accounts

    def _write(self, accounts: dict[str, list[str]]) -> None:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self._path.parent,
                                         prefix=f".{self._path.name}.", delete=False) as file:
            json.dump({"schema": SCHEMA, "accounts": accounts}, file, indent=1)
        os.replace(file.name, self._path)

    def has(self, account: str, name: str) -> bool:
        if name in self._unsaved.get(account, ()):
            return True
        try:
            return name in self._read().get(account, ())
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            return True

    def add(self, account: str, name: str) -> None:
        with self._lock:
            try:
                accounts = self._read()
                accounts[account] = sorted({*accounts.get(account, ()), name})
                self._write(accounts)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                # Otherwise the introduction would come back with every visit.
                self._unsaved.setdefault(account, set()).add(name)

    def move(self, account: str, to: str) -> None:
        """Keep what a person has seen when they get another account."""
        with self._lock:
            accounts = self._read()
            if account != to and (names := accounts.pop(account, None)) is not None:
                accounts[to] = names
                self._write(accounts)

    def forget(self, account: str) -> None:
        with self._lock:
            self._unsaved.pop(account, None)
            try:
                accounts = self._read()
                if accounts.pop(account, None) is not None:
                    self._write(accounts)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                pass  # The introduction can still be opened by its address.
