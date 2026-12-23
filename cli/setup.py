"""Set up Search with a few questions.

Nothing is changed before the last question. Run it again at any time: Enter
keeps what is set, "back" returns to the question before, and Ctrl+C leaves.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime
from ipaddress import ip_network
from pathlib import Path

from cli import api, crawl, library, site
from cli.settings import SETTINGS_FILE, Settings, SettingsError, read_settings, settings_from
from cli.web import web_search
from crawling.job import CrawlScope
from crawling.urls import UrlRejected, parse_url
from library.store import Library
from transports.live import (NotReady, attached_networks, live_crawler,
                             read_operator_networks, shares_address)

NONE = "none"
# Reserved for examples, so it is never crawled anyway. The operator file must
# name something: an empty one could also be a mistake.
EXAMPLE = "192.0.2.0/24"
NO_NETWORKS = f"{EXAMPLE}  # A reserved example. I said that I own no public address."
FIRST_PAGES = 10


class _Back(Exception):
    """The person wants the question before this one."""


@dataclass(frozen=True, slots=True)
class _Plan:
    settings: Settings
    listed: tuple[str, ...]  # What the operator file names now.
    added: tuple[str, ...] = ()  # Lines to add to it.
    shares: bool = True  # This computer has no public address of its own.


def _ask(question: str, default: str = "") -> str:
    while True:
        answer = input(f"{question}{f' [{default}]' if default else ''}: ").strip()
        if answer.lower() == "back":
            raise _Back
        if answer.isprintable():
            return answer or default
        print("Please use plain text.")


def _agrees(question: str) -> bool:
    while (answer := _ask(f"{question} (yes or no)", "yes").lower()) not in (
            "y", "yes", "n", "no"):
        print("Please answer yes or no.")
    return answer.startswith("y")


def _address(answer: str) -> str:
    """Complete an address as people type it."""
    return answer if "://" in answer else f"https://{answer}"


def _collections(plan: _Plan) -> _Plan:
    print("Your collections\n"
          "Search keeps the pages you save in this folder, on this computer.")
    while True:
        answer = _ask("Folder", plan.settings.collections)
        try:
            folder = Path(answer).expanduser()
            if folder.is_absolute() and (folder.is_dir() or not folder.exists()):
                return replace(plan, settings=replace(plan.settings, collections=answer))
        except (OSError, RuntimeError):  # Not readable, or an unknown ~name.
            pass
        print("Name a folder that starts with / or ~/.")


def _networks(plan: _Plan) -> _Plan:
    print("Addresses you own\n"
          "Search never visits private addresses, or networks this computer is part of. It cannot\n"
          "know the public addresses of your other servers, so name them here. They stay in a\n"
          "private file.")
    known = {*plan.listed}
    if known == {EXAMPLE}:
        print("You said that you have none. Enter keeps that; what you type is added.")
    elif known:
        print(f"The file names {len(known)} now. Enter keeps them; what you type is added.")
    else:
        print(f'Separate them with spaces. If you have no such server, answer "{NONE}".')
    while True:
        answer = _ask("Public addresses or networks",
                      " ".join(line.partition(" ")[0] for line in plan.added))
        if not answer and known:
            return replace(plan, added=())
        if answer.lower() == NONE:
            return replace(plan, added=() if known else (NO_NETWORKS,))
        if plan.added == (NO_NETWORKS,) and answer == EXAMPLE:
            return plan
        try:
            given = [str(ip_network(part)) for part in re.split(r"[\s,]+", answer) if part]
        except ValueError as error:
            print(f"That is not accepted: {error}.")
            continue
        if given:
            return replace(plan, added=tuple(
                network for network in dict.fromkeys(given) if network not in known))
        print(f'Name at least one, or answer "{NONE}".')


def _lookup(plan: _Plan) -> _Plan:
    print("Your shared address\n"
          "This computer shares a public address with its network, and that address can change.\n"
          "Before each crawl, Search asks a page you trust for it, to stay away from your own\n"
          "network. The page answers with the address alone, or on a line that starts with ip=.\n"
          f'Without such a page, crawls do not start. Answer "{NONE}" to do this later.')
    while True:
        answer = _ask("Page that tells your address", plan.settings.address_lookup or NONE)
        if answer.lower() == NONE:
            return replace(plan, settings=replace(plan.settings, address_lookup=None))
        try:
            url = parse_url(_address(answer))
            if url.scheme == "https":
                return replace(plan, settings=replace(plan.settings, address_lookup=url.url))
            print("It needs an address that starts with https://.")
        except UrlRejected as error:
            print(f"That is not accepted: {error.reason}.")


def _web(plan: _Plan) -> _Plan:
    print("Searching the web\n"
          "Search can ask a SearXNG server that you run or trust. That server receives your words\n"
          "and passes them to search engines, which see the server and not you. Your own pages are\n"
          f'never sent. Answer "{NONE}" to search only your own pages.')
    while True:
        answer = _ask("Address of the server", plan.settings.web_search or NONE)
        if answer.lower() == NONE:
            return replace(plan, settings=replace(plan.settings, web_search=None))
        chosen = replace(plan.settings, web_search=_address(answer))
        try:
            web_search(chosen)
            break
        except SettingsError as error:
            print(f"That is not accepted: {error}.")
    while True:
        language = _ask("Language of the results, such as en or en-US", chosen.web_language)
        try:
            settings_from({"web_language": language})
            return replace(plan, settings=replace(chosen, web_language=language))
        except SettingsError as error:
            print(f"That is not accepted: {error}.")


def _confirm(plan: _Plan) -> _Plan:
    settings = plan.settings
    owned = len({*plan.listed, *plan.added} - {EXAMPLE, NO_NETWORKS})
    lookup = ("not needed here" if not plan.shares else settings.address_lookup
              or "none, so crawls do not start")
    print(f"Check your answers\n"
          f"  Collections          {settings.collections}\n"
          f"  Addresses you own    {owned}\n"
          f"  Your shared address  {lookup}\n"
          f"  Searching the web    "
          + (f"{settings.web_search} in {settings.web_language}" if settings.web_search
             else "off"))
    if not _agrees("Save this?"):
        raise KeyboardInterrupt
    return plan


def _replace(path: Path, text: str) -> None:
    """Write a private file in one step. A link keeps pointing to it."""
    path = path.resolve()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", delete=False) as file:
        try:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
            os.replace(file.name, path)
        except BaseException:
            os.unlink(file.name)
            raise


def _save(plan: _Plan, before: Settings) -> bool:
    """Save what is new, the settings last. Return whether the settings changed."""
    if plan.added:
        path = Path(plan.settings.operator_networks).expanduser()
        old = path.read_text(encoding="utf-8") if path.exists() else (
            "# Public addresses I own. Search never visits them. Keep this file private.\n")
        _replace(path, "\n".join([old.rstrip("\n"), *plan.added]) + "\n")
    path = Path(SETTINGS_FILE).expanduser()
    if path.exists():
        if plan.settings == before:
            return False
        kept = path.with_name(f"{path.name}.before-{datetime.now(UTC):%Y%m%d-%H%M%S}")
        _replace(kept, path.read_text(encoding="utf-8"))
        print(f"The earlier settings are in {kept}.")
    values = {field.name: getattr(plan.settings, field.name) for field in fields(Settings)}
    _replace(path, "# GoreeCloud Search. 'gc-search setup' changes this file, and so can you.\n"
             + "".join(f"{name} = {json.dumps(value, ensure_ascii=False)}\n"
                       for name, value in values.items() if value is not None))
    return True


def _hints(settings: Settings, before: Settings) -> None:
    """Say what the new settings do not do by themselves."""
    old = Path(before.collections).expanduser()
    if settings.collections != before.collections and any(Library(old).names()):
        print(f"Your collections are still in {old}. Move them to the new folder yourself.")
    for part, name in ((site, "The web page"), (api, "The API")):
        if part.UNITS.are_on():
            print(f"{name} still uses the earlier settings. Turn it on again, or restart it with "
                  "systemctl --user.")


def _can_crawl(plan: _Plan) -> bool:
    """Go through everything a crawl needs, without visiting a website."""
    lookup = plan.settings.address_lookup
    if plan.shares and lookup is None:
        print("Crawls still need a page that tells your address. Run 'gc-search setup' again\n"
              "when you have one.")
        return False
    asks = f" This asks {parse_url(lookup).host} for your address." if plan.shares else ""
    if not _agrees(f"Test whether crawls can start?{asks}"):
        return False
    try:
        live_crawler(CrawlScope(frozenset({"example.org"})),
                     Path(plan.settings.operator_networks).expanduser(),
                     address_lookup=parse_url(lookup) if lookup else None)
    except (NotReady, RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Crawls cannot start yet: {error}")
        return False
    print("Crawls can start.")
    return True


def _first_website() -> None:
    """Lead to a first result with the commands a person will use later."""
    print("\nYour first website\n"
          f"Search can save up to {FIRST_PAGES} pages of a website now. Choose one that you own "
          "or may\ncopy. Enter skips this.")
    while answer := _ask("Address of a website"):
        try:
            url = parse_url(_address(answer))
        except UrlRejected as error:
            print(f"That is not accepted: {error.reason}.")
            continue
        if url.scheme != "https":
            print("Start with a website that has an https:// address.")
            continue
        name = re.sub(r"[^a-z0-9]+", "-", url.host.removeprefix("www."))[:63].strip("-")
        print(f"\n$ gc-search crawl {url.url} --into {name} --max-pages {FIRST_PAGES}")
        try:
            status = crawl.main([url.url, "--into", name, "--max-pages", str(FIRST_PAGES)],
                                prog="gc-search crawl")
        except SystemExit:
            status = 2
        if status == 130:  # Stopped by the person.
            return
        if status:
            print("That did not work. Try another website, or press Enter.")
            continue
        if words := _ask("\nNow look for a word from it. Enter skips this"):
            print(f"\n$ gc-search search {name} WORDS")
            library.main(["search", name, "--", words], prog="gc-search")
        return


def _next(settings: Settings) -> None:
    print("\nWhat you can do next\n"
          + ("  gc-search web WORDS                search the web and your pages\n"
             if settings.web_search else "")
          + "  gc-search crawl URL --into NAME    save pages of a website\n"
            "  gc-search search NAME WORDS        search saved pages\n"
            "  gc-search --help                   everything else\n"
            "  gc-search setup                    change these answers")


def is_first_use() -> bool:
    """Whether a person at a terminal has not been asked yet."""
    return (sys.stdin.isatty() and sys.stdout.isatty()
            and not Path(SETTINGS_FILE).expanduser().exists())


def main(arguments: list[str]) -> int:
    argparse.ArgumentParser(prog="gc-search setup", description=__doc__, allow_abbrev=False,
                            formatter_class=argparse.RawDescriptionHelpFormatter
                            ).parse_args(arguments)
    if not sys.stdin.isatty():
        print("Setup asks questions, so it needs a terminal. docs/INSTALL.md shows the files it "
              "writes.", file=sys.stderr)
        return 2
    try:
        before = read_settings()
        operator = Path(before.operator_networks).expanduser()
        try:
            listed = tuple(read_operator_networks(operator))
        except FileNotFoundError:
            listed = ()
        except ValueError as error:
            raise ValueError(f"{operator}: {error}") from None
        shares = shares_address(attached_networks())
    except (SettingsError, ValueError, RuntimeError, OSError,
            subprocess.SubprocessError) as error:
        print(f"Setup cannot start: {error}", file=sys.stderr)
        return 2
    plan = _Plan(before, listed, shares=shares)
    steps: list[Callable[[_Plan], _Plan]] = [
        _collections, _networks, *([_lookup] if shares else []), _web, _confirm]
    print("GoreeCloud Search finds things on the web and in websites you keep for yourself.\n"
          f"{len(steps)} short steps. Enter takes the answer in [brackets], \"back\" returns to the "
          "step\nbefore, and Ctrl+C leaves without changing anything.")
    saved, at = False, 0
    try:
        while at < len(steps):
            print(f"\nStep {at + 1} of {len(steps)}: ", end="")
            try:
                plan = steps[at](plan)
                at += 1
            except _Back:
                at = max(at - 1, 0)
        changed = _save(plan, before)
        saved = True
        print("Saved." if changed or plan.added else "Everything stays as it was.")
        if changed:
            _hints(plan.settings, before)
        try:
            if _can_crawl(plan):
                _first_website()
        except _Back:
            pass  # Everything before this is saved.
        _next(plan.settings)
    except (KeyboardInterrupt, EOFError):
        print("\nYour answers are saved." if saved else "\nNothing was changed.")
        return 0 if saved else 130
    except OSError as error:
        print(f"This could not be saved: {error}", file=sys.stderr)
        return 2
    return 0
