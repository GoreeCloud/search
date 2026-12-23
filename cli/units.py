"""Turn systemd user units on and off without touching anybody else's."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

UNIT_FOLDER = "~/.config/systemd/user"
COMMAND = "~/.local/bin/gc-search"
# Restrictions that every background part of Search gets.
RESTRICTIONS = """Nice=10
UMask=0077
NoNewPrivileges=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
SystemCallArchitectures=native
"""


class UnitError(Exception):
    """The units cannot be changed; the message is meant for the person."""


def systemctl(*arguments: str) -> str:
    done = subprocess.run(["systemctl", "--user", *arguments], check=False, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode:
        raise UnitError(f"systemctl {arguments[0]} failed: {done.stdout.strip()}")
    return done.stdout


class Units:
    """Unit files that begin with ``mark``. The last one is what gets enabled."""

    def __init__(self, mark: str, *names: str) -> None:
        self._mark = mark
        self._names = names

    def _paths(self) -> list[Path]:
        return [Path(UNIT_FOLDER).expanduser() / name for name in self._names]

    def _check(self) -> None:
        for path in self._paths():
            if path.is_symlink() or path.exists() and not path.read_text().startswith(self._mark):
                raise UnitError(f"{path} belongs to something else.")

    def are_on(self) -> bool:
        return all(path.exists() for path in self._paths())

    def turn_on(self, *contents: str) -> None:
        if not os.access(Path(COMMAND).expanduser(), os.X_OK):
            raise UnitError("Install Search first; see docs/INSTALL.md.")
        self._check()
        for path, content in zip(self._paths(), contents, strict=True):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{self._mark}\n{content}")
        systemctl("daemon-reload")
        systemctl("enable", self._names[-1])
        systemctl("restart", self._names[-1])

    def turn_off(self, *, stop: bool = False) -> None:
        """Disable the units. ``stop`` also ends what the last one has started."""
        self._check()
        if self.are_on():
            systemctl("disable", "--now", self._names[-1])
            if stop:
                systemctl("stop", *self._names)
        for path in self._paths():
            path.unlink(missing_ok=True)
        systemctl("daemon-reload")
