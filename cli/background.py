"""What crawls in the background have in common: one at a time, and resumable."""
from __future__ import annotations

import contextlib
import fcntl
import io
import json
import os
import sys
import tempfile
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cli import crawl
from crawling.resume import continuation
from library.records import load_report

STATE_FOLDER = "~/.local/state/goreecloud/search"
STOPPED = 130


class BusyError(Exception):
    """Another crawl holds the lock."""


@dataclass(frozen=True, slots=True)
class Run:
    """How a crawl ended. ``status`` is the exit status of ``gc-search crawl``."""
    status: int
    report: dict[str, Any] | None
    message: str
    resumed: bool

    @property
    def finished(self) -> bool:
        return self.report is not None and self.report["stopped"] == "complete"


def write_private(path: Path, content: Any) -> None:
    """Replace a private JSON file in one step."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", delete=False) as file:
        try:
            json.dump(content, file, ensure_ascii=False, indent=1)
            file.close()
            os.replace(file.name, path)
        except BaseException:
            os.unlink(file.name)
            raise


@contextlib.contextmanager
def only_one(folder: Path) -> Iterator[None]:
    """Hold the lock that every background crawl needs."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / "updates.lock").open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BusyError("Another update is running.") from None
        yield


class _Echo(io.TextIOBase):
    """Pass messages on and remember the last line."""

    def __init__(self, target: Any) -> None:
        self._target = target
        self.last = ""

    def write(self, text: str) -> int:
        self.last = next((line.strip() for line in reversed(text.splitlines())
                          if line.strip()), self.last)
        return self._target.write(text)

    def flush(self) -> None:
        self._target.flush()


def run_crawl(arguments: list[str], progress: Path, **hooks: Callable[..., Any]) -> Run:
    """Run a crawl command, going on from ``progress`` if that is usable."""
    command, resumed = list(arguments), False
    # Without usable progress it starts again rather than fail for ever.
    with contextlib.suppress(OSError, ValueError):
        continuation(load_report(progress))
        command += ["--resume", str(progress)]
        resumed = True
    reports: list[dict[str, Any]] = []
    echo = _Echo(sys.stderr)
    with contextlib.redirect_stderr(echo):
        try:
            status = crawl.main(command, prog="gc-search crawl", on_report=reports.append, **hooks)
        except SystemExit as error:
            status = error.code
        except Exception:  # noqa: BLE001 - one defect must not stop the others
            traceback.print_exc()
            status = 2
    return Run(status, reports[0] if reports else None, echo.last[:300], resumed)


def save_progress(path: Path, report: dict[str, Any]) -> None:
    """Keep addresses and hashes only: page text belongs in the collection."""
    kept = ("url", "requested_url", "sha256")
    write_private(path, {**report, "pages": [{name: page[name] for name in kept}
                                             for page in report["pages"]]})

