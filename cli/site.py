"""Run the web page of Search for people who have signed in.

The page listens on a private file socket. A web server in front must check
the sign-in of every request; docs/WEB-PAGE.md shows how.
"""
from __future__ import annotations

import argparse
import re
import shlex
import signal
import sys
import time
from pathlib import Path

from cli import jobs
from cli.background import STATE_FOLDER
from cli.settings import SettingsError, read_settings
from cli.units import RESTRICTIONS, UnitError, Units
from cli.web import web_search
from crawls.queue import QueueError
from library.store import Library, LibraryError
from webapp.application import WebPage
from webapp.habits import Habits
from webapp.people import People, PeopleError, Person
from webapp.seen import Seen
from webapp.server import Server
from webapp.websites import owner

START_CHECKS = 60
PEOPLE_FILE = "~/.config/goreecloud/search/people.json"
UNITS = Units("# Written by 'gc-search site on'", "goreecloud-search-site.service")
SERVICE = f"""[Unit]
Description=GoreeCloud Search: web page
After=network-online.target
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
ExecStart=%h/.local/bin/gc-search site run @OPTIONS@
Restart=on-failure
RestartSec=5
MemoryMax=1G
TasksMax=64
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
{RESTRICTIONS}
[Install]
WantedBy=default.target
"""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gc-search site", description=__doc__,
                                     allow_abbrev=False)
    commands = parser.add_subparsers(dest="command")
    for name, text in (("run", "Serve until stopped with Ctrl+C."),
                       ("on", "Serve in the background, using a systemd user service.")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--socket", type=Path, required=True, metavar="FILE",
                             help="where to listen, in a folder only you can open")
        command.add_argument("--address", required=True, metavar="URL",
                             help="where people open the page")
        command.add_argument("--sign-in", metavar="URL", help="where people sign in")
        command.add_argument("--withdraw-offline", action="store_true",
                             help="take what devices keep for use without a connection off them "
                                  "again, if that part is faulty")
    commands.add_parser("off", help="Stop serving in the background.")
    person = commands.add_parser("person", help="Choose who may use the page.").add_subparsers(
        dest="action", required=True)
    add = person.add_parser("add", help="Let a person in, or change what they may do.")
    add.add_argument("name")
    add.add_argument("--account", required=True,
                     help="the fixed identifier that the sign-in gives the account")
    add.add_argument("--read", action="append", default=[], metavar="COLLECTION")
    add.add_argument("--web", action="store_true", help="also let them search the web")
    add.add_argument("--websites", metavar="COLLECTION",
                     help="also let them choose websites to keep in this collection, which may "
                          "be new; needs 'gc-search jobs on'")
    move = person.add_parser("move", help="Give a person another account and keep their "
                                          "settings. Stop the page first.")
    move.add_argument("name")
    move.add_argument("--account", required=True, help="the new fixed identifier")
    person.add_parser("remove", help="Lock a person out at once.").add_argument("name")
    return parser


def _seen() -> Seen:
    return Seen(Path(STATE_FOLDER).expanduser() / "seen.json")


def _habits() -> Habits:
    return Habits(Path(STATE_FOLDER).expanduser() / "habits.json")


def _run(people: People, options: argparse.Namespace) -> int:
    settings = read_settings()
    asked: list[int] = []
    page = WebPage(Library(Path(settings.collections).expanduser()), people, options.address,
                   web=web_search(settings), sign_in=options.sign_in,
                   crawls=jobs.queue(), crawls_are_on=jobs.are_on, seen=_seen(),
                   habits=_habits(), offline_is_withdrawn=options.withdraw_offline)
    with Server(page, options.socket.expanduser()) as server:
        # Only take a note: an exception raised in a handler can get lost.
        previous = {number: signal.signal(number, lambda number, frame: asked.append(number))
                    for number in (signal.SIGINT, signal.SIGTERM)}
        print(f"Serving {options.address}", file=sys.stderr, flush=True)
        try:
            server.serve_until(lambda: bool(asked))
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)
    return 0


def _turn_on(options: argparse.Namespace) -> None:
    given = [f"--socket={options.socket.expanduser().absolute()}", f"--address={options.address}"]
    if options.sign_in:
        given.append(f"--sign-in={options.sign_in}")
    if options.withdraw_offline:
        given.append("--withdraw-offline")
    # Quoting for a shell and for systemd differ, so only plain values are taken.
    if any(not re.fullmatch(r"[A-Za-z0-9_./:=@+-]+", part) or shlex.quote(part) != part
           for part in given):
        raise UnitError("Use plain paths and addresses, without spaces or special characters.")
    WebPage(Library(Path()), People(Path()), options.address, sign_in=options.sign_in)
    started = time.time()
    UNITS.turn_on(SERVICE.replace("@OPTIONS@", " ".join(given)))
    path = options.socket.expanduser()
    for _ in range(START_CHECKS):
        if path.is_socket() and path.stat().st_mtime >= started - 1:
            return
        time.sleep(0.25)
    raise UnitError("The page did not start. See 'journalctl --user -u goreecloud-search-site'.")


def _show(people: People) -> None:
    print(f"The web page is {'on' if UNITS.are_on() else 'off, unless a container serves it'}.")
    for person in people.everyone():
        print(f"{person.name}  may read {', '.join(person.collections) or 'nothing saved'}"
              f"{' and search the web' if person.web else ''}"
              f"{f' and keep websites in {person.websites}' if person.websites else ''}")
    if not people.everyone():
        print("Nobody may use it yet.")


def _end_crawls(people: People, before: list[Person]) -> None:
    """Cancel the crawls of collections that nobody may add websites to any more."""
    for name in {person.websites for person in before} \
            - {person.websites for person in people.everyone()} - {None}:
        jobs.queue().cancel_all(owner(name))


def main(arguments: list[str]) -> int:
    options = _parser().parse_args(arguments)
    people = People(Path(PEOPLE_FILE).expanduser())
    try:
        if options.command == "run":
            return _run(people, options)
        if options.command == "on":
            _turn_on(options)
            print("The web page is on.")
        elif options.command == "off":
            UNITS.turn_off()
            print("The web page is off. The list of people is kept.")
        elif options.command == "person" and options.action == "add":
            before = people.everyone()
            library = Library(Path(read_settings().collections).expanduser())
            for name in options.read:
                if not library.exists(name):
                    raise LibraryError(f"There is no collection named {name}.")
            people.add(options.name, options.account, options.read, web=options.web,
                       websites=options.websites)
            _end_crawls(people, before)
            print(f"{options.name} may use the web page.")
        elif options.command == "person" and options.action == "move":
            earlier = people.move(options.name, options.account)
            _seen().move(earlier, options.account)
            _habits().move(earlier, options.account)
            print(f"{options.name} uses the page with the other account now.")
        elif options.command == "person":
            before = people.everyone()
            people.remove(options.name)
            _end_crawls(people, before)
            for person in before:
                if person.name == options.name:
                    _seen().forget(person.account)
                    _habits().forget(person.account)
            print(f"{options.name} may no longer use the web page.")
        else:
            _show(people)
    except (PeopleError, LibraryError, QueueError, SettingsError, UnitError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2
    except OSError as error:
        print(f"This did not work: {error.strerror}", file=sys.stderr)
        return 2
    return 0
