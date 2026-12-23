"""Leave an engine alone for some hours after it has refused to answer.

Asking again right away only prolongs a refusal. Each further refusal doubles
the pause, and an answer ends it. Nothing is ever asked just to find out: the
next search after a pause includes the engine again. The file holds names of
engines and times, never words.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from threading import Lock
from typing import Any, Protocol

from federation.answer import PAUSED, REFUSALS, WebAnswer

SCHEMA = "goreecloud.search.pauses/1"
FIRST_SECONDS, LONGEST_SECONDS = 2 * 3600, 24 * 3600


class ChoosingWeb(Protocol):
    """A web search service that can be asked for some of its engines."""
    service: str

    def ask(self, query: str, page: int = 1, *,
            engines: Sequence[str] | None = None) -> WebAnswer:
        """Return web results, or raise ``federation.answer.ProviderError``."""


class Pauses:
    """A private file that every part of Search on this computer shares."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self._path = path
        self._clock = clock
        self._lock = Lock()
        self._unsaved: dict[str, dict[str, Any]] | None = None

    def _read(self) -> dict[str, dict[str, Any]]:
        """Return the known pauses. A damaged file is the same as none."""
        if self._unsaved is not None:
            return self._unsaved
        try:
            content = json.loads(self._path.read_text(encoding="utf-8"))
            if content["schema"] != SCHEMA:
                return {}
            return {str(name): {"until": float(entry["until"]), "refusals": int(entry["refusals"])}
                    for name, entry in content["engines"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError,
                RecursionError):
            return {}

    def _write(self, engines: dict[str, dict[str, Any]]) -> None:
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self._path.parent,
                                             prefix=f".{self._path.name}.", delete=False) as file:
                json.dump({"schema": SCHEMA, "engines": engines}, file, indent=1)
            os.replace(file.name, self._path)
            self._unsaved = None
        except OSError:
            self._unsaved = engines  # At least this program goes on sparing the engine.

    def choose(self, engines: Sequence[str]) -> tuple[list[str], list[str]]:
        """Return the engines to ask now, never none, and those to leave out."""
        now, known = self._clock(), self._read()
        # A time further away than any pause comes from a clock that was wrong.
        paused = {name: known[name]["until"] for name in engines
                  if name in known and now < known[name]["until"] <= now + LONGEST_SECONDS}
        if len(paused) == len(engines):
            del paused[min(paused, key=paused.__getitem__)]
        return [name for name in engines if name not in paused], list(paused)

    def note(self, asked: Sequence[str], answer: WebAnswer) -> None:
        """Learn from an answer which of the engines asked have refused."""
        reasons = dict(zip(answer.silent, answer.reasons, strict=False))
        with self._lock:
            known = self._read()
            after = {name: dict(entry) for name, entry in known.items()}
            for name in asked:
                reason = reasons.get(name, "")
                if name not in answer.silent:
                    after.pop(name, None)
                elif reason.startswith(REFUSALS):
                    # When the service itself did not ask, this is no new refusal.
                    count = after.get(name, {"refusals": 0})["refusals"] + (
                        not reason.endswith(PAUSED))
                    count = min(max(count, 1), 10)
                    pause = min(FIRST_SECONDS * 2 ** (count - 1), LONGEST_SECONDS)
                    after[name] = {"until": self._clock() + pause, "refusals": count}
            if after != known:
                self._write(after)


class PatientWeb:
    """A web search service whose refusing engines are spared for a while."""

    def __init__(self, web: ChoosingWeb, engines: Sequence[str], pauses: Pauses) -> None:
        self._web = web
        self._engines = list(engines)
        self._pauses = pauses

    @property
    def service(self) -> str:
        return self._web.service

    def ask(self, query: str, page: int = 1) -> WebAnswer:
        asked, left_out = self._pauses.choose(self._engines)
        answer = self._web.ask(query, page, engines=asked)
        self._pauses.note(asked, answer)
        return replace(answer, left_out=tuple(left_out))
