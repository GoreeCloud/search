"""Let programs on this computer read chosen collections through the API."""
from __future__ import annotations

import argparse
import os
import signal
import sys
import time
from pathlib import Path

from api.keys import KeyFile, KeysError
from api.operations import Api
from api.server import ADDRESS, DEFAULT_PORT, Server, hosts, is_serving
from cli import jobs
from cli.settings import SettingsError, read_settings
from cli.units import RESTRICTIONS, UnitError, Units
from cli.web import web_search
from crawls.queue import QueueError
from library.store import Library, LibraryError

START_CHECKS = 60
KEY_FILE = "~/.config/goreecloud/search/api-keys.json"
UNITS = Units("# Written by 'gc-search api on'", "goreecloud-search-api.service")
SERVICE = f"""[Unit]
Description=GoreeCloud Search: API for this computer
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
ExecStart=%h/.local/bin/gc-search api run --port @PORT@
Restart=on-failure
RestartSec=5
MemoryMax=1G
RestrictAddressFamilies=AF_INET
{RESTRICTIONS}
[Install]
WantedBy=default.target
"""


def _port(value: str) -> int:
    port = int(value) if value.isascii() and value.isdigit() else 0
    if not 1024 <= port <= 65535:
        raise argparse.ArgumentTypeError("use a port from 1024 to 65535")
    return port


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gc-search api", description=__doc__,
                                     allow_abbrev=False)
    commands = parser.add_subparsers(dest="command")
    for name, text in (("run", "Serve until stopped with Ctrl+C."),
                       ("on", "Serve in the background, using a systemd user service.")):
        commands.add_parser(name, help=text).add_argument(
            "--port", type=_port, default=DEFAULT_PORT, help="default: %(default)s")
    commands.add_parser("off", help="Stop serving in the background.")
    keys = commands.add_parser("key", help="Add or remove a key.").add_subparsers(
        dest="action", required=True)
    add = keys.add_parser("add", help="Make a key and show it once.")
    add.add_argument("name")
    add.add_argument("--read", action="append", default=[], metavar="COLLECTION",
                     help="a collection the key may read; repeat it for more")
    add.add_argument("--crawl", action="append", default=[], metavar="COLLECTION",
                     help="a collection it may crawl public sites into, which may be new; "
                          "this does not include reading")
    add.add_argument("--web", action="store_true",
                     help="also let it search the web through the service in the settings")
    add.add_argument("--output", type=Path, metavar="FILE",
                     help="save the key in this new private file instead of showing it")
    keys.add_parser("remove", help="Make a key useless at once.").add_argument("name")
    return parser


def _library() -> Library:
    return Library(Path(read_settings().collections).expanduser())


def _add(keys: KeyFile, name: str, collections: list[str], crawl: list[str], web: bool,
         output: Path | None) -> None:
    library = _library()
    if not (collections or crawl):
        raise KeysError("Name a collection with --read or --crawl.")
    for collection in (*crawl, *collections):  # This also refuses unusable names.
        if not library.exists(collection) and collection not in crawl:
            raise LibraryError(f"There is no collection named {collection}.")
    if output is None:
        print(keys.add(name, collections, web=web, crawl=crawl))
        print("Keep this key safe. It cannot be shown again.", file=sys.stderr)
        return
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        try:
            file.write(keys.add(name, collections, web=web, crawl=crawl))
        except BaseException:
            output.unlink()
            raise
    print(f"The key is in {output}.")


def _run(keys: KeyFile, port: int, revision: str | None) -> int:
    asked: list[int] = []
    api = Api(_library(), keys, hosts(port), revision=revision, web=web_search(read_settings()),
              crawls=jobs.queue(), crawls_are_on=jobs.UNITS.are_on)
    with Server(api, port) as server:
        # The handler only takes a note. An exception raised in it can get lost,
        # and the service would then ignore that it was asked to stop.
        previous = {number: signal.signal(number, lambda number, frame: asked.append(number))
                    for number in (signal.SIGINT, signal.SIGTERM)}
        print(f"Serving on http://{ADDRESS}:{port}/v1", file=sys.stderr, flush=True)
        try:
            server.serve_until(lambda: bool(asked))
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)
    return 0


def _wait(port: int) -> None:
    for _ in range(START_CHECKS):
        if is_serving(port):
            return
        time.sleep(0.25)
    raise UnitError("The API did not start. See 'journalctl --user -u goreecloud-search-api'.")


def _show(keys: KeyFile) -> None:
    print(f"The API is {'on' if UNITS.are_on() else 'off'} in the background.")
    for access, added_at in keys.entries():
        rights = [f"{verb} {', '.join(sorted(names))}" for verb, names in
                  (("read", access.collections), ("crawl into", access.crawl)) if names]
        rights += ["search the web"] if access.web else []
        print(f"{access.name}  may {' and '.join(rights)}  added {added_at[:10]}")
    if not keys.entries():
        print("There are no keys, so nothing can be read.")


def main(arguments: list[str], *, revision: str | None = None) -> int:
    options = _parser().parse_args(arguments)
    keys = KeyFile(Path(KEY_FILE).expanduser())
    try:
        if options.command == "run":
            return _run(keys, options.port, revision)
        if options.command == "on":
            UNITS.turn_on(SERVICE.replace("@PORT@", str(options.port)))
            _wait(options.port)
            print(f"The API is on at http://{ADDRESS}:{options.port}/v1.")
        elif options.command == "off":
            UNITS.turn_off()
            print("The API is off. Keys are kept.")
        elif options.command == "key" and options.action == "add":
            _add(keys, options.name, options.read, options.crawl, options.web, options.output)
        elif options.command == "key":
            keys.remove(options.name)
            jobs.queue().cancel_all(options.name)
            print(f"The key {options.name} no longer works.")
        else:
            _show(keys)
    except (KeysError, LibraryError, QueueError, SettingsError, UnitError) as error:
        print(error, file=sys.stderr)
        return 2
    except OSError as error:
        print(f"This did not work: {error.strerror}", file=sys.stderr)
        return 2
    return 0
