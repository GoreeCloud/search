"""Serve the API on this computer only. The one first-party module that listens.

Every connection carries one request, has one deadline and holds one of a few
places. Nothing about a request is ever logged.
"""
from __future__ import annotations

import json
import socket
import socketserver
import sys
from collections.abc import Callable
from contextlib import suppress
from http.server import BaseHTTPRequestHandler
from threading import BoundedSemaphore, Timer

from api.operations import MAX_BODY_BYTES, Answer, Api, Problem, Request, refusal

ADDRESS = "127.0.0.1"
DEFAULT_PORT = 17480
REQUEST_SECONDS = 15.0
PLACES = 8
_SINGLE = ("authorization", "content-length", "content-type", "host", "transfer-encoding")
_HEADERS = {
    "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin", "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff", "Connection": "close",
}
_BUSY = Problem(503, "unavailable", "Too many requests at the same time.", Retry_After="1")


def hosts(port: int) -> frozenset[str]:
    return frozenset({f"{ADDRESS}:{port}", f"localhost:{port}"})


def is_serving(port: int) -> bool:
    """Say whether this program answers on ``port``."""
    with suppress(OSError), socket.create_connection((ADDRESS, port), timeout=1) as probe:
        probe.sendall(b"GET /v1 HTTP/1.0\r\n\r\n")
        return b"\r\nServer: " + _Handler.server_version.encode() in probe.recv(4096)
    return False


def encode(body: dict) -> bytes:
    """Return JSON that also stays inert if something reads it as markup."""
    text = json.dumps(body, ensure_ascii=True, separators=(",", ":"))
    return (text.replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026").encode("ascii"))


class _Handler(BaseHTTPRequestHandler):
    server_version = "GoreeCloudSearch"
    sys_version = ""
    timeout = REQUEST_SECONDS
    server: Server

    def __getattr__(self, name: str):
        if name.startswith("do_"):  # Whatever the method, the API decides.
            return self._serve
        raise AttributeError(name)

    def _serve(self) -> None:
        try:
            headers: dict[str, str] = {}
            for name, value in self.headers.items():
                if name.lower() in _SINGLE and name.lower() in headers:
                    raise Problem(400, "invalid_request", "A header is repeated.")
                headers[name.lower()] = value.strip()
            answer = self.server.api.answer(
                Request(self.command, self.path, headers, lambda: self._body(headers)))
        except Problem as problem:
            answer = refusal(problem)
        except Exception as error:  # noqa: BLE001 - an answer must never carry details
            answer = self._defect(error)
        self._send(answer)

    @staticmethod
    def _defect(error: Exception) -> Answer:
        print(f"A request failed: {type(error).__name__}", file=sys.stderr, flush=True)
        return refusal(Problem(500, "internal_error", "The service has a defect."))

    def _body(self, headers: dict[str, str]) -> bytes:
        length = headers.get("content-length", "")
        if "transfer-encoding" in headers or not (length.isascii() and length.isdigit()):
            raise Problem(400, "invalid_request", "State the length of the body.")
        if len(length) > 9 or int(length) > MAX_BODY_BYTES:
            raise Problem(413, "too_large", f"Send at most {MAX_BODY_BYTES} bytes.")
        body = self.rfile.read(int(length))
        if len(body) != int(length):
            raise Problem(400, "invalid_request", "The body is incomplete.")
        return body

    def _send(self, answer: Answer) -> None:
        content = encode(answer.body)
        self.request_version = "HTTP/1.0"  # Otherwise bad requests get no headers.
        self.send_response(answer.status)
        for name, value in {**_HEADERS, **answer.headers,
                            "Content-Length": str(len(content))}.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def send_error(self, code: int, message: str | None = None,
                   explain: str | None = None) -> None:
        """Answer requests that are not even valid HTTP in the same form."""
        self.close_connection = True
        self._send(refusal(Problem(400, "invalid_request", "This is not a valid request.")))

    def log_message(self, format: str, *arguments: object) -> None:
        """Keep no log: it would record what people look for."""


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, api: Api, port: int) -> None:
        self.api = api
        self._places = BoundedSemaphore(PLACES)
        super().__init__((ADDRESS, port), _Handler)

    timeout = 0.25  # How long one look for a new connection takes.

    def serve_until(self, stopped: Callable[[], bool]) -> None:
        while not stopped():
            self.handle_request()

    def process_request(self, request: socket.socket, client_address: object) -> None:
        if self._places.acquire(blocking=False):
            super().process_request(request, client_address)
            return
        content = encode(refusal(_BUSY).body)
        head = "".join(f"{name}: {value}\r\n" for name, value in {
            **_HEADERS, **_BUSY.headers, "Content-Length": str(len(content))}.items())
        with suppress(OSError):
            request.settimeout(0.2)
            request.sendall(f"HTTP/1.0 503 Busy\r\n{head}\r\n".encode() + content)
        self.shutdown_request(request)

    def process_request_thread(self, request: socket.socket, client_address: object) -> None:
        def expire() -> None:
            with suppress(OSError):  # It may have ended by itself just now.
                request.shutdown(socket.SHUT_RDWR)

        timer = Timer(REQUEST_SECONDS, expire)
        timer.daemon = True
        timer.start()
        try:
            super().process_request_thread(request, client_address)
        finally:
            timer.cancel()
            self._places.release()

    def handle_error(self, request: object, client_address: object) -> None:
        """A client that goes away is no event; anything else was handled."""
