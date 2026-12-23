"""Carry requests to an application and its replies back, within strict limits.

Every connection carries one request, has one deadline and holds one of a few
places. Nothing about a request is ever logged. The application decides about
everything else; it never sees a socket.
"""
from __future__ import annotations

import socket
import socketserver
import sys
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler
from threading import BoundedSemaphore, Timer
from typing import Protocol

MAX_BODY_BYTES = 16 * 1024
REQUEST_SECONDS = 15.0
PLACES = 8


@dataclass(frozen=True, slots=True)
class Request:
    """A request as received. Header names are lowercase; ``body`` reads it."""
    method: str
    target: str
    headers: Mapping[str, str]
    body: Callable[[], bytes]


@dataclass(frozen=True, slots=True)
class Reply:
    status: int
    content: bytes
    headers: Mapping[str, str] = field(default_factory=dict)


class Refused(Exception):
    """The request cannot be carried; ``code`` is stable, ``message`` for a person."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


class Application(Protocol):
    def reply(self, request: Request) -> Reply:
        """Answer a request."""

    def refuse(self, problem: Refused) -> Reply:
        """Answer a request that never reached ``reply``."""


class _Handler(BaseHTTPRequestHandler):
    server_version = "GoreeCloudSearch"
    sys_version = ""
    timeout = REQUEST_SECONDS
    server: LimitedServer

    def __getattr__(self, name: str):
        if name.startswith("do_"):  # Whatever the method, the application decides.
            return self._serve
        raise AttributeError(name)

    def _serve(self) -> None:
        application = self.server.application
        try:
            headers: dict[str, str] = {}
            for name, value in self.headers.items():
                if name.lower() in self.server.single and name.lower() in headers:
                    raise Refused(400, "invalid_request", "A header is repeated.")
                headers[name.lower()] = value.strip()
            reply = application.reply(
                Request(self.command, self.path, headers, lambda: self._body(headers)))
        except Refused as problem:
            reply = application.refuse(problem)
        except Exception as error:  # noqa: BLE001 - an answer must never carry details
            print(f"A request failed: {type(error).__name__}", file=sys.stderr, flush=True)
            reply = application.refuse(
                Refused(500, "internal_error", "The service has a defect."))
        self._send(reply)

    def _body(self, headers: dict[str, str]) -> bytes:
        length = headers.get("content-length", "")
        if "transfer-encoding" in headers or not (length.isascii() and length.isdigit()):
            raise Refused(400, "invalid_request", "State the length of the body.")
        if len(length) > 9 or int(length) > MAX_BODY_BYTES:
            raise Refused(413, "too_large", f"Send at most {MAX_BODY_BYTES} bytes.")
        body = self.rfile.read(int(length))
        if len(body) != int(length):
            raise Refused(400, "invalid_request", "The body is incomplete.")
        return body

    def _send(self, reply: Reply) -> None:
        self.request_version = "HTTP/1.0"  # Otherwise bad requests get no headers.
        self.send_response(reply.status)
        for name, value in {**reply.headers, "Connection": "close",
                            "Content-Length": str(len(reply.content))}.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(reply.content)

    def send_error(self, code: int, message: str | None = None,
                   explain: str | None = None) -> None:
        """Answer requests that are not even valid HTTP in the same form."""
        self.close_connection = True
        self._send(self.server.application.refuse(
            Refused(400, "invalid_request", "This is not a valid request.")))

    def log_message(self, format: str, *arguments: object) -> None:
        """Keep no log: it would record what people look for."""


class LimitedServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """Listen where a subclass says, for one application."""
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 16
    timeout = 0.25  # How long one look for a new connection takes.
    # Headers that decide something must not come twice.
    single = frozenset({"authorization", "content-length", "content-type", "host",
                        "transfer-encoding"})

    def __init__(self, application: Application, address: object) -> None:
        self.application = application
        self._places = BoundedSemaphore(PLACES)
        super().__init__(address, _Handler)

    def serve_until(self, stopped: Callable[[], bool]) -> None:
        tidy = getattr(self.application, "tidy", lambda: None)
        while not stopped():
            self.handle_request()  # It waits for a moment only.
            tidy()

    def process_request(self, request: socket.socket, client_address: object) -> None:
        if self._places.acquire(blocking=False):
            super().process_request(request, client_address)
            return
        reply = self.application.refuse(
            Refused(503, "unavailable", "Too many requests at the same time."))
        head = "".join(f"{name}: {value}\r\n" for name, value in {
            **reply.headers, "Retry-After": "1", "Connection": "close",
            "Content-Length": str(len(reply.content))}.items())
        with suppress(OSError):
            request.settimeout(0.2)
            request.sendall(f"HTTP/1.0 503 Busy\r\n{head}\r\n".encode() + reply.content)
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
