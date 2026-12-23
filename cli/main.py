"""The installed ``gc-search`` command: crawling and collections in one place."""
from __future__ import annotations

import sys
from pathlib import Path

from cli import crawl, library, schedule

REVISION_FILE = Path(__file__).resolve().parents[1] / "REVISION"
ABOUT = """GoreeCloud Search, development version {revision}
Help and source: https://github.com/GoreeCloud/search
Report a problem: https://github.com/GoreeCloud/search/issues
Report a security problem privately: see SECURITY.md in the source"""
HELP = """
other commands:
  crawl               Crawl sites into a collection; see 'gc-search crawl --help'.
  schedule            Choose collections to keep up to date, and see how that goes.
  update              Update the scheduled collections that are due.
  version             Show the installed version and where to get help."""


def main(arguments: list[str] | None = None) -> int:
    given = sys.argv[1:] if arguments is None else arguments
    if given[:1] == ["crawl"]:
        return crawl.main(given[1:], prog="gc-search crawl")
    if given in (["version"], ["--version"]):
        revision = (REVISION_FILE.read_text().strip() if REVISION_FILE.exists()
                    else "not installed (running from source)")
        print(ABOUT.format(revision=revision))
        return 0
    if given[:1] in (["schedule"], ["update"]):
        return schedule.main(given[0], given[1:])
    if given[:1] in (["list"], ["search"]):
        schedule.warn()
    return library.main(given, prog="gc-search", more=HELP)


if __name__ == "__main__":
    raise SystemExit(main())
