"""A direct HTTP/1.1 GET that connects only to one pinned address.

This implements ``crawling.job.Transport`` on the standard library. The host
name is used for TLS verification, SNI and the Host header, and is never
resolved here. Each request uses one new connection, ignores proxy settings,
and is bounded by one deadline that covers connecting, the TLS handshake, the
request, the headers and the body.
"""
from __future__ import annotations

import http.client
import io
import socket
import ssl
import time
from collections.abc import Mapping

from crawling.egress import Destination
from crawling.job import Response, TransportError
from crawling.urls import CrawlUrl

# Bytes accepted beyond the body: status line, headers and chunk framing.
_FRAMING_ALLOWANCE = 64 * 1024
_SINGLE_VALUED = frozenset({
    "content-encoding", "content-length", "content-type", "location",
    "transfer-encoding",
})


class _ReceivedTooMuch(Exception):
    """The peer sent more than the request may receive in total."""


class _Reader(io.RawIOBase):
    """Read a socket until an absolute deadline or a total byte allowance."""

    def __init__(self, channel: socket.socket, deadline: float, allowance: int) -> None:
        self._channel = channel
        self._deadline = deadline
        self._allowance = allowance

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        if self._allowance <= 0:
            raise _ReceivedTooMuch
        self._channel.settimeout(_remaining(self._deadline))
        view = memoryview(buffer)[:self._allowance]
        count = self._channel.recv_into(view)
        self._allowance -= count
        return count


class _Channel:
    """The part of a socket that ``http.client`` uses, with bounded reads."""

    def __init__(self, channel: socket.socket, deadline: float, allowance: int) -> None:
        self._channel = channel
        self._deadline = deadline
        self._reader = io.BufferedReader(_Reader(channel, deadline, allowance))

    def sendall(self, data: bytes) -> None:
        self._channel.settimeout(_remaining(self._deadline))
        self._channel.sendall(data)

    def makefile(self, mode: str) -> io.BufferedReader:
        return self._reader

    def close(self) -> None:
        """The caller owns the socket and closes it once the body is read."""


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def _headers(message: http.client.HTTPMessage) -> dict[str, str]:
    """Lowercase names and join repeats, refusing repeats that disagree."""
    headers: dict[str, str] = {}
    for name, value in message.items():
        key, value = name.lower(), value.strip()
        if key not in headers:
            headers[key] = value
        elif key not in _SINGLE_VALUED:
            headers[key] = f"{headers[key]}, {value}"
        elif headers[key] != value:
            raise TransportError("protocol_error")
    return headers


class DirectTransport:
    """Fetch pinned destinations. Certificate verification cannot be disabled."""

    def __init__(self, context: ssl.SSLContext | None = None) -> None:
        if context is None:
            context = ssl.create_default_context()
        if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
            raise ValueError("the TLS context must verify certificates and names")
        self._context = context

    def get(self, destination: Destination, url: CrawlUrl,
            headers: Mapping[str, str], max_bytes: int,
            timeout: float) -> Response:
        return self._send("GET", None, destination, url, headers, max_bytes, timeout)

    def post(self, destination: Destination, url: CrawlUrl,
             headers: Mapping[str, str], body: bytes, max_bytes: int,
             timeout: float) -> Response:
        """Send ``body``. Crawls never do; see ``transports.provider``."""
        return self._send("POST", body, destination, url, headers, max_bytes, timeout)

    def _send(self, method: str, content: bytes | None, destination: Destination,
              url: CrawlUrl, headers: Mapping[str, str], max_bytes: int,
              timeout: float) -> Response:
        if (destination.host, destination.port) != (url.host, url.port):
            raise ValueError("the destination does not belong to this URL")
        deadline = time.monotonic() + timeout
        family = socket.AF_INET6 if ":" in destination.address else socket.AF_INET
        try:
            with socket.socket(family, socket.SOCK_STREAM) as plain:
                plain.settimeout(_remaining(deadline))
                plain.connect((destination.address, destination.port))
                if url.scheme == "http":
                    return self._exchange(plain, method, content, url, headers, max_bytes,
                                          deadline)
                plain.settimeout(_remaining(deadline))
                with self._context.wrap_socket(
                        plain, server_hostname=destination.host) as secure:
                    return self._exchange(secure, method, content, url, headers, max_bytes,
                                          deadline)
        except _ReceivedTooMuch:
            raise TransportError("body_too_large") from None
        except TimeoutError:
            raise TransportError("timeout") from None
        except ssl.SSLError:
            raise TransportError("tls_failed") from None
        except http.client.HTTPException:
            raise TransportError("protocol_error") from None
        except OSError:
            raise TransportError("connection_failed") from None

    @staticmethod
    def _exchange(channel: socket.socket, method: str, content: bytes | None, url: CrawlUrl,
                  headers: Mapping[str, str], max_bytes: int,
                  deadline: float) -> Response:
        # Asked first: a peer that has hung up by the end has no address any more.
        peer = channel.getpeername()[0]
        connection = http.client.HTTPConnection(url.host, url.port)
        connection.sock = _Channel(channel, deadline,
                                   2 * max_bytes + _FRAMING_ALLOWANCE)
        connection.putrequest(method, url.target, skip_host=True,
                              skip_accept_encoding=True)
        connection.putheader("Host", url.origin.partition("://")[2])
        for name, value in headers.items():
            connection.putheader(name, value)
        if content is not None:
            connection.putheader("Content-Length", str(len(content)))
        connection.putheader("Connection", "close")
        connection.endheaders(content)
        with connection.getresponse() as reply:
            received = _headers(reply.headers)
            if reply.length is not None and reply.length > max_bytes:
                raise TransportError("body_too_large")
            body = reply.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise TransportError("body_too_large")
            if reply.length:
                raise TransportError("protocol_error")
            return Response(reply.status, received, body, peer)
