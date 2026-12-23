#!/usr/bin/env python3
"""Measure how many ordinary searches our own collections could answer.

``ask`` sends every search in ``searches.txt`` to the web search service in the
settings, slowly, and saves the addresses it returns in a private file. It ends
at the first refusal: a search engine that is asked too often stops answering
everybody who uses the same service.
``report`` works from that file and uses no network. It shows for how many
searches a website is among the first results, which is the most that keeping
that website could cover, and how many searches the collections already cover.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "engines/trafilatura"), str(ROOT)]

from cli.settings import read_settings  # noqa: E402
from cli.web import web_search  # noqa: E402
from federation.answer import ProviderError  # noqa: E402
from library.query import InvalidQuery  # noqa: E402
from library.store import Library  # noqa: E402

FIRST = 10


def searches() -> list[tuple[str, str]]:
    lines = Path(__file__).with_name("searches.txt").read_text(encoding="utf-8").splitlines()
    return [tuple(line.split(": ", 1)) for line in lines if line and not line.startswith("#")]


def ask(output: Path, pause: float) -> None:
    service = web_search(read_settings())
    if service is None:
        raise SystemExit("Web search is off.")
    found = json.loads(output.read_text(encoding="utf-8")) if output.exists() else []
    known = {entry["words"] for entry in found}
    for kind, words in searches():
        if words in known:
            continue
        time.sleep(pause)
        try:
            answer = service.ask(words)
            silent = ", ".join((*answer.silent, *answer.left_out))
        except ProviderError as error:
            silent = error.reason
        if silent:
            raise SystemExit(f"Stopped after {len(found)} searches. No answer from: {silent}."
                             " Wait some hours, then run this again to go on.")
        found.append({"kind": kind, "words": words, "urls": [hit.url for hit in answer.hits]})
        with os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w",
                       encoding="utf-8") as file:
            json.dump(found, file)
        print(f"{len(found)} {len(answer.hits)}", flush=True)


def site(url: str) -> str:
    """Group the language and mobile editions of a website."""
    parts = (urlsplit(url).hostname or "").split(".")
    keep = 3 if len(parts) > 2 and len(parts[-1]) == 2 and len(parts[-2]) <= 3 else 2
    return ".".join(parts[-keep:])


def page(url: str) -> str:
    return url.partition("://")[2].removeprefix("www.").rstrip("/")


def report(source: Path, shown: int) -> None:
    answers = json.loads(source.read_text(encoding="utf-8"))
    total = len(answers)
    where, kinds = defaultdict(set), defaultdict(Counter)
    for number, answer in enumerate(answers):
        for url in answer["urls"][:FIRST]:
            where[site(url)].add(number)
            kinds[site(url)][answer["kind"]] += 1
    print(f"{total} searches, first {FIRST} results each, {len(where)} websites")
    left, covered = dict(where), set()
    print("\nMost searches covered by adding one website after the other:")
    for _ in range(shown):
        best = max(left, key=lambda name: (len(left[name] - covered), name))
        if not left[best] - covered:
            break
        covered |= left.pop(best)
        print(f"  {best:28} alone {len(where[best]):3}  together {len(covered):3}"
              f"  {100 * len(covered) / total:3.0f} %"
              f"  {', '.join(kind for kind, _ in kinds[best].most_common(3))}")
    library = Library(Path(read_settings().collections).expanduser())
    names, same, any_result = list(library.names()), 0, 0
    for answer in answers:
        wanted, own = {page(url) for url in answer["urls"][:FIRST]}, []
        for name in names:
            try:
                with library.open(name, read_seconds=5) as collection:
                    own += [hit.url for hit in collection.search(answer["words"]).hits]
            except InvalidQuery:
                continue
        same += bool(wanted & {page(url) for url in own})
        any_result += bool(own)
    print(f"\nOwn collections ({len(names)}): something found for {any_result} searches,"
          f" one of the first web results for {same}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("ask", help="Ask the web once, and save the addresses.")
    first.add_argument("output", type=Path)
    first.add_argument("--pause", type=float, default=60.0, help="seconds (default: %(default)s)")
    second = commands.add_parser("report", help="Evaluate saved addresses, offline.")
    second.add_argument("answers", type=Path)
    second.add_argument("--websites", type=int, default=20)
    options = parser.parse_args()
    if options.command == "ask":
        ask(options.output, max(30.0, options.pause))
    else:
        report(options.answers, options.websites)


if __name__ == "__main__":
    main()
