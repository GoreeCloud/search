"""Remember on which days a person opened a website, if they have turned that on.

Only names of websites and days are kept: no addresses of pages, no times and
no words. Everything here serves one purpose, adding the websites a person uses
often to the ones they keep.
"""
from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Any

SCHEMA = "goreecloud.search.habits/1"
DAYS_NEEDED, WITHIN = 3, timedelta(days=30)
ADDED_A_DAY, ADDED_IN_ALL = 3, 30
MAX_NAMES = 300
REFUSED_FOR = timedelta(days=90)
ADD_ON_COUNTS_FOR = timedelta(days=14)


@dataclass(slots=True)
class Habit:
    """What is known about one account. Days are written as 2026-12-31."""
    on: bool = False
    visits: dict[str, list[str]] = field(default_factory=dict)
    added: dict[str, str] = field(default_factory=dict)
    refused: dict[str, str] = field(default_factory=dict)  # Nothing could be saved there.
    never: list[str] = field(default_factory=list)
    add_on: str | None = None  # The last day on which the add-on reported.


def _today() -> date:
    return datetime.now(UTC).date()


def _habit(entry: Any) -> Habit:
    """Read one entry strictly, so that a damaged file cannot turn anything on."""
    habit = Habit(**{each.name: entry[each.name] for each in fields(Habit)})
    days = [*habit.added.values(), *habit.refused.values(), *filter(None, (habit.add_on,)),
            *(day for visited in habit.visits.values() for day in visited)]
    for day in days:
        date.fromisoformat(day)
    if type(habit.on) is not bool or type(habit.never) is not list \
            or any(type(name) is not str for name in habit.never):
        raise ValueError("it is damaged")
    return habit


class Habits:
    """A private file with a :class:`Habit` for each account."""

    def __init__(self, path: Path, today: Callable[[], date] = _today) -> None:
        self._path = path
        self._today = today
        self._lock = Lock()

    def _read(self) -> dict[str, Habit]:
        try:
            content = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if content["schema"] != SCHEMA:
            raise ValueError("it has another format")
        return {account: _habit(entry) for account, entry in content["accounts"].items()}

    def _write(self, habits: dict[str, Habit]) -> None:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self._path.parent,
                                         prefix=f".{self._path.name}.", delete=False) as file:
            json.dump({"schema": SCHEMA, "accounts": {
                account: asdict(habit) for account, habit in habits.items()}}, file, indent=1)
        os.replace(file.name, self._path)

    def of(self, account: str) -> Habit:
        """Return what is known, or that nothing is on when it cannot be read."""
        try:
            return self._read().get(account, Habit())
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            return Habit()

    def _change(self, account: str, change: Callable[[Habit], None]) -> bool:
        """Change what is known about an account whose habits are on. Say if it is saved."""
        with self._lock:
            try:
                habits = self._read()
                if (habit := habits.get(account)) is None or not habit.on:
                    return False
                change(habit)
                self._write(habits)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                return False  # Opening a website and searching go on without it.
        return True

    def move(self, account: str, to: str) -> None:
        """Keep what a person has chosen when they get another account."""
        with self._lock:
            habits = self._read()
            if account != to and (habit := habits.pop(account, None)) is not None:
                habits[to] = habit
                self._write(habits)

    def turn(self, account: str, on: bool) -> None:
        """Turn it on or off. Turning it off also forgets what was counted."""
        with self._lock:
            try:
                habits = self._read()
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                habits = {}  # A person asked for this, so a damaged file is replaced.
            habit = habits.setdefault(account, Habit())
            habit.on = on
            if not on:
                habit.visits, habit.add_on = {}, None
            self._write(habits)

    def forget(self, account: str) -> None:
        """Forget everything about an account."""
        with self._lock:
            try:
                habits = self._read()
                if habits.pop(account, None) is not None:
                    self._write(habits)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                self._path.unlink(missing_ok=True)  # Rather everything than nothing.

    def clear(self, account: str) -> None:
        """Forget what was counted, but not which websites are unwanted."""
        self._change(account, lambda habit: habit.visits.clear())

    def _is_open(self, habit: Habit, name: str) -> bool:
        since = habit.refused.get(name)
        return not (name in habit.added or name in habit.never
                    or since and date.fromisoformat(since) + REFUSED_FOR > self._today())

    def note(self, account: str, name: str) -> None:
        """Count today for a website that is not decided yet."""
        def change(habit: Habit) -> None:
            today = self._today()
            for other, days in list(habit.visits.items()):
                kept = [day for day in days if today - date.fromisoformat(day) < WITHIN]
                if kept:
                    habit.visits[other] = kept
                else:
                    del habit.visits[other]
            if self._is_open(habit, name):
                days = habit.visits.pop(name, [])  # The latest one comes last.
                habit.visits[name] = sorted({*days, today.isoformat()})[-DAYS_NEEDED:]
            while len(habit.visits) > MAX_NAMES:
                del habit.visits[next(iter(habit.visits))]
        self._change(account, change)

    def is_wanted(self, account: str, name: str, *, often: bool = False) -> bool:
        """Whether to add a website now. ``often`` says that the add-on has counted."""
        habit, today = self.of(account), self._today()
        counted = [day for day in habit.visits.get(name, ())
                   if today - date.fromisoformat(day) < WITHIN]
        return (habit.on and self._is_open(habit, name)
                and (often or len(counted) >= DAYS_NEEDED)
                and len(habit.added) < ADDED_IN_ALL
                and list(habit.added.values()).count(today.isoformat()) < ADDED_A_DAY)

    def mark_added(self, account: str, name: str) -> bool:
        def change(habit: Habit) -> None:
            habit.added[name] = self._today().isoformat()
            habit.refused.pop(name, None)  # Its days stay, in case adding it fails.
        return self._change(account, change)

    def unmark_added(self, account: str, name: str) -> None:
        """It is not there after all, so it may be added another time."""
        self._change(account, lambda habit: habit.added.pop(name, None))

    def mark_refused(self, account: str, name: str) -> None:
        def change(habit: Habit) -> None:
            habit.refused[name] = self._today().isoformat()
            habit.added.pop(name, None)
            habit.visits.pop(name, None)
        self._change(account, change)

    def mark_unwanted(self, account: str, name: str) -> None:
        """A person removed a website, whoever added it, so it stays away."""
        def change(habit: Habit) -> None:
            habit.added.pop(name, None)
            if name not in habit.never:
                habit.never.append(name)
            habit.visits.pop(name, None)
        self._change(account, change)

    def allow_again(self, account: str, name: str) -> None:
        self._change(account, lambda habit: name in habit.never and habit.never.remove(name))

    def add_on_reported(self, account: str) -> None:
        def change(habit: Habit) -> None:
            habit.add_on = self._today().isoformat()
        self._change(account, change)

    def counts_results(self, account: str) -> bool:
        """Whether opening a result has to be counted here, because no add-on does it."""
        habit = self.of(account)
        return habit.on and not (habit.add_on and self._today() - date.fromisoformat(habit.add_on)
                                 < ADD_ON_COUNTS_FOR)
