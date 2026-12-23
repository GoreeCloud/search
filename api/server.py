"""Serve the API on this computer only."""
from __future__ import annotations

import json
import socket
from contextlib import suppress

from api.operations import Answer, Api, Problem, refusal
from serving.http import LimitedServer, Refused, Reply, Request

ADDRESS = "127.0.0.1"
DEFAULT_PORT = 17480
_HEADERS = {
    "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin", "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def hosts(port: int) -> frozenset[str]:
    return frozenset({f"{ADDRESS}:{port}", f"localhost:{port}"})


def is_serving(port: int) -> bool:
    """Say whether this program answers on ``port``."""
    with suppress(OSError), socket.create_connection((ADDRESS, port), timeout=1) as probe:
        probe.sendall(b"GET /v1 HTTP/1.0\r\n\r\n")
        return b"\r\nServer: GoreeCloudSearch" in probe.recv(4096)
    return False


def encode(body: dict) -> bytes:
    """Return JSON that also stays inert if something reads it as markup."""
    text = json.dumps(body, ensure_ascii=True, separators=(",", ":"))
    return (text.replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026").encode("ascii"))


class _Json:
    """The API as an application that speaks JSON over HTTP."""

    def __init__(self, api: Api) -> None:
        self._api = api

    def reply(self, request: Request) -> Reply:
        return self._written(self._api.answer(request))

    def refuse(self, problem: Refused) -> Reply:
        return self._written(refusal(Problem(problem.status, problem.code, problem.message)))

    @staticmethod
    def _written(answer: Answer) -> Reply:
        return Reply(answer.status, encode(answer.body), {**_HEADERS, **answer.headers})


class Server(LimitedServer):
    def __init__(self, api: Api, port: int) -> None:
        super().__init__(_Json(api), (ADDRESS, port))
