"""What a device keeps of Search, so that it opens without a connection.

Only files that are the same for everybody, and never anything that a person
looked for, saved or may see.
"""
from __future__ import annotations

import json
from base64 import b64encode
from hashlib import sha256
from pathlib import Path

from webapp import pages

_STATIC = Path(__file__).with_name("static")

PAGE = pages.offline()
PAGE_ADDRESS = f"/offline?v={sha256(PAGE).hexdigest()[:12]}"


def _integrity(content: bytes) -> str:
    return f"sha256-{b64encode(sha256(content).digest()).decode()}"


# The page comes first; the worker looks for it there.
KEPT = {PAGE_ADDRESS: _integrity(PAGE),
        **{address: _integrity(_STATIC.joinpath(file[1:]).read_bytes())
           for address, file in {**pages.FILES, "/icon.svg": "/icon.svg"}.items()}}


def worker() -> bytes:
    """The service worker. Any change to it or to a file makes a new version."""
    text = _STATIC.joinpath("worker.js").read_text("utf-8")
    files = json.dumps(KEPT, indent=2)
    version = sha256((text + files).encode()).hexdigest()[:12]
    return text.replace("$VERSION", version, 1).replace("$FILES", files, 1).encode("utf-8")


def withdrawn() -> bytes:
    return _STATIC.joinpath("withdrawn.js").read_bytes()
