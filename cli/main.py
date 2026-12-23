"""The installed ``gc-search`` command: crawling and collections in one place."""
from __future__ import annotations

import sys
from pathlib import Path

from cli import api, crawl, jobs, library, schedule, setup, site, web

REVISION_FILE = Path(__file__).resolve().parents[1] / "REVISION"
ABOUT = """GoreeCloud Search, development version {revision}
Help and source: https://github.com/GoreeCloud/search
Report a problem: https://github.com/GoreeCloud/search/issues
Report a security problem privately: see SECURITY.md in the source"""
HELP = """
other commands:
  setup               Answer a few questions to get started, or change the answers.
  web                 Search the web and your collections together.
  crawl               Crawl sites into a collection; see 'gc-search crawl --help'.
  schedule            Choose collections to keep up to date, and see how that goes.
  update              Update the scheduled collections that are due.
  api                 Let programs on this computer read chosen collections.
  jobs                Carry out the crawls that programs ask for.
  site                Run the web page for people who have signed in.
  version             Show the installed version and where to get help."""


def _revision() -> str | None:
    return REVISION_FILE.read_text().strip() if REVISION_FILE.exists() else None


def main(arguments: list[str] | None = None) -> int:
    given = sys.argv[1:] if arguments is None else arguments
    if given[:1] == ["setup"] or not given and setup.is_first_use():
        return setup.main(given[1:])
    if given[:1] == ["crawl"]:
        return crawl.main(given[1:], prog="gc-search crawl")
    if given in (["version"], ["--version"]):
        print(ABOUT.format(revision=_revision() or "not installed (running from source)"))
        return 0
    if given[:1] == ["web"]:
        return web.main(given[1:])
    if given[:1] == ["site"]:
        return site.main(given[1:])
    if given[:1] == ["jobs"]:
        return jobs.main(given[1:])
    if given[:1] == ["api"]:
        return api.main(given[1:], revision=_revision())
    if given[:1] in (["schedule"], ["update"]):
        return schedule.main(given[0], given[1:])
    if given[:1] in (["list"], ["search"]):
        schedule.warn()
    return library.main(given, prog="gc-search", more=HELP)


if __name__ == "__main__":
    raise SystemExit(main())
