"""Who may use the web page, and what each person may do.

People sign in elsewhere. Search only learns the fixed identifier of the
account, and serves nobody who is not listed here, even after a valid sign-in.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = "goreecloud.search.people/1"
_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_ACCOUNT = re.compile(r"[A-Za-z0-9_-]{16,128}")


class PeopleError(Exception):
    """The list cannot do this; the message is meant for the person."""


@dataclass(frozen=True, slots=True)
class Person:
    name: str
    account: str
    collections: tuple[str, ...]
    web: bool
    websites: str | None = None  # The collection for websites this person chooses.

    @property
    def readable(self) -> tuple[str, ...]:
        """Every collection that this person may read."""
        return tuple(dict.fromkeys((*self.collections, *filter(None, (self.websites,)))))


class People:
    """A private file, read afresh for every request."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def everyone(self) -> list[Person]:
        try:
            content = json.loads(self._path.read_text(encoding="utf-8"))
            if content["schema"] != SCHEMA:
                raise ValueError("it has another format")
            found = [self._person(name, entry)
                     for name, entry in sorted(content["people"].items())]
            if len({person.account for person in found}) != len(found):
                raise ValueError("an account is listed twice")
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError, AttributeError,
                RecursionError) as error:
            raise PeopleError(f"{self._path} cannot be used: {error}") from None
        return found

    @staticmethod
    def _person(name: str, entry: Any) -> Person:
        collections, websites = entry["collections"], entry.get("websites")
        if not (_NAME.fullmatch(name) and _ACCOUNT.fullmatch(entry["account"])
                and type(collections) is list and type(entry["web"]) is bool
                and all(type(item) is str for item in collections)
                and (websites is None or _NAME.fullmatch(websites))):
            raise ValueError("it is damaged")
        return Person(name, entry["account"], tuple(collections), entry["web"], websites)

    def recognize(self, account: str) -> Person | None:
        return next((person for person in self.everyone() if person.account == account), None)

    def _write(self, people: Iterable[Person]) -> None:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        content = {"schema": SCHEMA, "saved_at": datetime.now(UTC).isoformat(timespec="seconds"),
                   "people": {person.name: {"account": person.account,
                                            "collections": list(person.collections),
                                            "web": person.web, "websites": person.websites}
                              for person in people}}
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self._path.parent,
                                         prefix=f".{self._path.name}.", delete=False) as file:
            json.dump(content, file, indent=1)
        os.replace(file.name, self._path)

    def add(self, name: str, account: str, collections: Iterable[str], *, web: bool,
            websites: str | None = None) -> None:
        """Add a person, or replace what they may do."""
        if not _NAME.fullmatch(name):
            raise PeopleError("A name uses a-z, 0-9 and inner hyphens.")
        if not _ACCOUNT.fullmatch(account):
            raise PeopleError("This is not the identifier of an account.")
        if websites is not None and not _NAME.fullmatch(websites):
            raise PeopleError("A collection name uses a-z, 0-9 and inner hyphens.")
        others = [person for person in self.everyone() if person.name != name]
        if any(person.account == account for person in others):
            raise PeopleError("This account is already listed under another name.")
        self._write([*others, Person(name, account, tuple(sorted(set(collections))), web,
                                     websites)])

    def move(self, name: str, account: str) -> str:
        """Give a person another account, and return the earlier one."""
        before = next((person for person in self.everyone() if person.name == name), None)
        if before is None:
            raise PeopleError(f"There is nobody named {name}.")
        self.add(name, account, before.collections, web=before.web, websites=before.websites)
        return before.account

    def remove(self, name: str) -> None:
        everyone = self.everyone()
        if all(person.name != name for person in everyone):
            raise PeopleError(f"There is nobody named {name}.")
        self._write(person for person in everyone if person.name != name)
