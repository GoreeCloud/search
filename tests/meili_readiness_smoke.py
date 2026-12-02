"""Exercise readiness against a disposable local Meilisearch binary."""
import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from search import library, library_readiness


def run(binary):
    with socket.socket() as port_socket:
        port_socket.bind(("127.0.0.1", 0))
        port = port_socket.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    master = secrets.token_urlsafe(32)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(path, data=None):
        r = urllib.request.Request(base + path,
            data=None if data is None else json.dumps(data).encode(),
            headers={"Authorization": f"Bearer {master}", "Content-Type": "application/json"})
        with opener.open(r, timeout=2) as response:
            return json.load(response)

    with tempfile.TemporaryDirectory(prefix="gc-meili-readiness-") as tmp:
        process = subprocess.Popen([str(binary), "--http-addr", f"127.0.0.1:{port}"],
            cwd=tmp, env={"MEILI_ENV": "production", "MEILI_NO_ANALYTICS": "true",
                          "MEILI_MASTER_KEY": master},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.monotonic() + 15
            while time.monotonic() < end:
                if process.poll() is not None:
                    raise RuntimeError("disposable Meilisearch exited")
                try:
                    if request("/health")["status"] == "available":
                        break
                except (OSError, urllib.error.URLError):
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError("disposable Meilisearch did not become healthy")

            key = request("/keys", {"description": "disposable Search fixture",
                "actions": ["search"], "indexes": ["public_documents"], "expiresAt": None})["key"]
            with patch.dict(os.environ, {"MEILI_URL": base, "MEILI_SEARCH_KEY": key}, clear=True):
                assert library_readiness() == "not_configured"
                task = request("/indexes", {"uid": "public_documents", "primaryKey": "id"})["taskUid"]
                end = time.monotonic() + 15
                while time.monotonic() < end:
                    status = request(f"/tasks/{task}")["status"]
                    if status == "succeeded":
                        break
                    if status in ("failed", "canceled"):
                        raise RuntimeError("disposable public index could not be created")
                    time.sleep(.1)
                else:
                    raise RuntimeError("disposable public index creation timed out")
                assert library_readiness() == "reachable"
                assert library("synthetic", "library", 2, 1) == ([], False)
                with patch.dict(os.environ, {"MEILI_SEARCH_KEY": "synthetic-invalid-key"}):
                    assert library_readiness() == "denied"
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
    print("REAL_MEILI_READINESS_SMOKE_PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="local, independently verified Meilisearch executable")
    run(parser.parse_args().binary.resolve(strict=True))
