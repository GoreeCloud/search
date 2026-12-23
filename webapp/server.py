"""Serve the web page on a private file socket, for the web server in front.

There is no network address, so nothing but a program with access to the
folder of the socket can speak to Search, and nobody can pretend to have
signed in from elsewhere.
"""
from __future__ import annotations

import os
import socket
from pathlib import Path

from serving.http import LimitedServer
from webapp.application import ACCOUNT_HEADER, WebPage


def _is_served(path: Path) -> bool:
    with socket.socket(socket.AF_UNIX) as visitor:
        visitor.settimeout(1)
        try:
            visitor.connect(str(path))
        except (ConnectionRefusedError, FileNotFoundError):
            return False
        except OSError:  # It is there, but busy.
            return True
    return True


class Server(LimitedServer):
    address_family = socket.AF_UNIX
    single = LimitedServer.single | {ACCOUNT_HEADER, "origin", "sec-fetch-site"}

    def __init__(self, page: WebPage, path: Path) -> None:
        folder = path.parent
        if folder.is_symlink() or folder.stat().st_uid != os.getuid() \
                or folder.stat().st_mode & 0o077:
            raise ValueError("the folder of the socket must be private")
        if path.is_socket():
            if _is_served(path):
                raise ValueError("another program already serves this socket")
            path.unlink()  # Left behind by a service that was killed.
        self._bound: Path | None = None
        before = os.umask(0o177)
        try:
            super().__init__(page, str(path))
        finally:
            os.umask(before)
        self._bound = path

    def server_close(self) -> None:
        super().server_close()
        if self._bound is not None:  # Anything else there is not ours to remove.
            self._bound.unlink(missing_ok=True)
