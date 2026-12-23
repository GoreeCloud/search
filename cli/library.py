"""Keep crawled pages in private collections and search them offline."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path

from cli.settings import SettingsError, read_settings
from library.query import InvalidQuery
from library.records import read_report
from library.store import MAX_RESULTS, Library, LibraryError


def printable(text: str) -> str:
    """Page text may hold terminal control sequences; show none of them."""
    return "".join(char if char.isprintable() else " " for char in text)


def _parser(prog: str, more: str, folder: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=__doc__, epilog=more,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--folder", type=Path, default=Path(folder),
                        help="where collections are kept (default: %(default)s)")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, text: str, *, collection: bool = True) -> argparse.ArgumentParser:
        added = commands.add_parser(name, help=text, description=text)
        if collection:
            added.add_argument("collection")
        return added

    command("list", "Show every collection.", collection=False)
    command("add", "Add the pages of crawl reports, creating the collection if needed."
            ).add_argument("reports", nargs="+", type=Path, metavar="REPORT")
    search = command("search", "Find pages. All words but small ones must appear; use \"a phrase\", "
                     "-exclude and begin*.")
    search.add_argument("words", nargs="*",
                        help="leave out to be asked; they then stay out of the shell history")
    search.add_argument("--limit", type=int, default=10, choices=range(1, MAX_RESULTS + 1),
                        metavar=f"1-{MAX_RESULTS}")
    search.add_argument("--json", action="store_true")
    command("show", "Print the text of one page.").add_argument("number", type=int)
    command("delete", "Delete one page for good.").add_argument("number", type=int)
    command("remove", "Delete a whole collection for good.").add_argument(
        "--confirm", metavar="COLLECTION", required=True,
        help="the name again; this cannot be undone")
    command("verify", "Check a collection and its index.")
    command("rebuild", "Make the index again from the stored pages.")
    command("backup", "Copy a collection to a new private file."
            ).add_argument("target", type=Path)
    return parser


def _run(options: argparse.Namespace) -> int:
    library = Library(options.folder.expanduser())
    if options.command == "list":
        for name in library.names():
            with library.open(name) as collection:
                print(f"{name}  {len(collection)} pages")
        if not any(library.names()):
            print("There are no collections yet. 'gc-search crawl URL --into NAME' makes one.",
                  file=sys.stderr)
        return 0
    name = options.collection
    if options.command == "add":
        harvests = [read_report(path) for path in options.reports]
        with library.open(name, create=True) as collection:
            for path, harvest in zip(options.reports, harvests, strict=True):
                changes = asdict(collection.add(harvest))
                print(f"{path}: " + ", ".join(f"{count} {kind}"
                                              for kind, count in changes.items()))
        return 0
    if options.command == "remove":
        if options.confirm != name:
            raise LibraryError("The two names differ. Nothing was deleted.")
        library.remove(name)
        print(f"Deleted {name}.")
        return 0
    with library.open(name) as collection:
        if options.command == "search":
            words = " ".join(options.words) or input("Search: ")
            results = collection.search(words, limit=options.limit)
            if options.json:
                print(json.dumps(asdict(results), ensure_ascii=True))
                return 0 if results.hits else 1
            for hit in results.hits:
                print(f"{hit.id}  {printable(hit.title) or '(no title)'}\n"
                      f"    {hit.url}\n    {printable(hit.excerpt)}\n"
                      f"    Retrieved {hit.fetched_at}\n")
            print(f"{results.total} found, {len(results.hits)} shown.")
            return 0 if results.hits else 1
        if options.command == "show":
            record = collection.get(options.number)
            if record is None:
                raise LibraryError(f"There is no page {options.number} in {name}.")
            print(f"{printable(record.title)}\n{record.url}\nRetrieved "
                  f"{record.fetched_at}\n")
            print("\n".join(map(printable, record.text.splitlines())))
        elif options.command == "delete":
            if not collection.delete(options.number):
                raise LibraryError(f"There is no page {options.number} in {name}.")
            print(f"Deleted page {options.number}.")
        elif options.command == "verify":
            collection.verify()
            print(f"{name} is sound: {len(collection)} pages.")
        elif options.command == "rebuild":
            collection.rebuild()
            collection.verify()
            print(f"Rebuilt the index of {len(collection)} pages.")
        else:
            collection.backup(options.target)
            print(f"Copied {name} to {options.target}.")
    return 0


def main(arguments: list[str] | None = None, *, prog: str = "python -m cli.library",
         more: str = "") -> int:
    try:
        parser = _parser(prog, more, read_settings().collections)
        return _run(parser.parse_args(arguments))
    except (LibraryError, InvalidQuery, SettingsError) as error:
        print(error, file=sys.stderr)
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"This did not work: {error}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
