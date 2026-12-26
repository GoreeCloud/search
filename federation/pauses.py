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
from collections.abc import Callable, Collection, Sequence
from contextlib import suppress
from dataclasses import replace
from itertools import zip_longest
from pathlib import Path
from threading import Lock
from typing import Any, Protocol
from zlib import crc32

from federation.answer import (PAUSED, REFUSALS, SLOW, UNUSABLE, ProviderError, WebAnswer,
                               WebHit)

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

    def note(self, asked: Sequence[str], answer: WebAnswer,
             replaceable: Collection[str] = ()) -> None:
        """Learn from an answer which of the engines asked have refused.

        An engine that others can stand in for also rests after any other failure,
        except when it was only slow. Without a stand-in, trying again is better.
        """
        reasons = dict(zip(answer.silent, answer.reasons, strict=False))
        with self._lock:
            known = self._read()
            after = {name: dict(entry) for name, entry in known.items()}
            for name in asked:
                reason = reasons.get(name, "")
                if name not in answer.silent and name not in answer.unusable:
                    after.pop(name, None)
                elif (name in answer.unusable or reason.startswith(REFUSALS)
                      or name in replaceable and reason != SLOW):
                    # When the service itself did not ask, this is no new refusal.
                    count = after.get(name, {"refusals": 0})["refusals"] + (
                        not reason.endswith(PAUSED))
                    count = min(max(count, 1), 10)
                    pause = min(FIRST_SECONDS * 2 ** (count - 1), LONGEST_SECONDS)
                    after[name] = {"until": self._clock() + pause, "refusals": count}
            if after != known:
                self._write(after)


class PatientWeb:
    """A web search service whose refusing engines are spared for a while.

    ``engines`` can name engines that stand in for each other, such as "bing|yahoo".
    They take turns, so that each is asked less often. When one of them fails, the
    same search asks the next one, and nobody has to hear about it. ``last_resort``
    is asked only when all the others together gave no result.
    """

    def __init__(self, web: ChoosingWeb, engines: Sequence[str], pauses: Pauses, *,
                 last_resort: str | None = None) -> None:
        self._web = web
        self._groups = [[name.strip() for name in names.split("|")] for names in engines]
        self._pauses = pauses
        self._last_resort = last_resort

    @property
    def service(self) -> str:
        return self._web.service

    def ask(self, query: str, page: int = 1) -> WebAnswer:
        # The same words always lead to the same turn, or the second page of a list
        # would come from another engine than the first.
        turn = crc32(" ".join(query.split()).casefold().encode("utf-8", "replace"))
        engines = [name for group in self._groups for name in group]
        ready, _ = self._pauses.choose(engines)
        waiting = [[name for name in group if name in ready] for group in self._groups]
        waiting = [names[turn % len(names):] + names[:turn % len(names)] if names else []
                   for names in waiting]
        left_out = tuple(group[0] for group, names in zip(self._groups, waiting, strict=True)
                         if not names)
        answers: list[WebAnswer] = []
        failed: dict[int, tuple[str, str]] = {}  # What a group without an answer said first.
        asked = {number: names.pop(0) for number, names in enumerate(waiting) if names}
        while asked:
            try:
                answer = self._web.ask(query, page, engines=list(asked.values()))
            except ProviderError:
                if not answers:
                    raise
                break  # The first engines did answer.
            self._pauses.note(list(asked.values()), answer, {
                name for number, name in asked.items() if len(self._groups[number]) > 1})
            answers.append(answer)
            reasons = dict(zip(answer.silent, answer.reasons, strict=False))
            again = {}
            for number, name in asked.items():
                silent = name in answer.silent or name in answer.unusable
                if silent:
                    failed.setdefault(number, (name, UNUSABLE if name in answer.unusable
                                               else reasons.get(name, "")))
                elif any(name in hit.engines for hit in answer.hits):
                    failed.pop(number, None)
                    continue
                else:  # It found nothing, which can be the truth.
                    failed.pop(number, None)
                if waiting[number]:
                    again[number] = waiting[number].pop(0)
            asked = again
        if self._last_resort and not any(answer.hits for answer in answers):
            with suppress(ProviderError):  # It is no loss: there was nothing before.
                answers.append(replace(self._web.ask(query, page, engines=[self._last_resort]),
                                       silent=(), reasons=()))
        named = {name for group in self._groups for name in group}
        others = [(name, reason) for name, reason in zip_longest(
            answers[0].silent, answers[0].reasons, fillvalue="") if name not in named]
        said = [*(failed[number] for number in sorted(failed)), *others]
        return WebAnswer(_together([answer.hits for answer in answers]),
                         tuple(name for name, _ in said), tuple(reason for _, reason in said),
                         left_out)


def _together(lists: Sequence[Sequence[WebHit]]) -> tuple[WebHit, ...]:
    """Put lists from several rounds into one, best places first, each page once."""
    found: dict[str, WebHit] = {}
    for places in zip_longest(*lists):
        for hit in filter(None, places):
            kept = found.get(hit.url)
            found[hit.url] = hit if kept is None else replace(
                kept, engines=tuple(dict.fromkeys((*kept.engines, *hit.engines))))
    return tuple(found.values())
