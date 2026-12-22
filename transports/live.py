"""Assemble a crawler that may use the network. This is the only entry point.

Private infrastructure is excluded in three ways: non-public addresses are
always denied, networks this host is attached to are denied automatically, and
the operator must supply a private file naming every other network they own.
Without that file no live crawler can be built. Documents are always read in the
sandboxed worker, and assembly fails on a host that cannot run it.
"""
from __future__ import annotations

import json
import socket
import subprocess
from collections.abc import Callable, Iterable
from ipaddress import ip_interface, ip_network
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread

from crawling.egress import EgressPolicy
from crawling.job import Crawler, CrawlLimits, CrawlScope
from transports.direct import DirectTransport
from workers.client import IsolatedReader

_IP_COMMAND = "/usr/bin/ip"
_MAX_CONFIG_BYTES = 64 * 1024


class SystemResolver:
    """Resolve a fully qualified name through the system, with a time limit."""

    def __init__(self, timeout: float = 10.0) -> None:
        self._timeout = timeout

    def __call__(self, host: str) -> list[str]:
        results: SimpleQueue[list[str] | None] = SimpleQueue()

        def resolve() -> None:
            try:
                # The final dot keeps local search domains and host files out.
                found = socket.getaddrinfo(f"{host}.", None, type=socket.SOCK_STREAM,
                                           flags=socket.AI_ADDRCONFIG)
                results.put(list(dict.fromkeys(entry[4][0] for entry in found)))
            except (OSError, UnicodeError):
                results.put(None)

        Thread(target=resolve, daemon=True).start()
        try:
            answers = results.get(timeout=self._timeout)
        except Empty:
            raise TimeoutError("name resolution timed out") from None
        if answers is None:
            raise OSError("name resolution failed")
        return answers


def attached_networks() -> list[str]:
    """Return every network this host has an address in (Linux)."""
    listing = subprocess.run([_IP_COMMAND, "-json", "address"], check=True,
                             capture_output=True, timeout=10, env={})
    networks = {
        str(ip_interface(f"{entry['local']}/{entry['prefixlen']}").network)
        for link in json.loads(listing.stdout)
        for entry in link.get("addr_info", ()) if "local" in entry}
    if not networks:
        raise RuntimeError("no local address was found")
    return sorted(networks)


def read_operator_networks(path: Path) -> list[str]:
    """Read one network per line; ``#`` starts a comment. Empty is an error."""
    with path.open("rb") as file:
        raw = file.read(_MAX_CONFIG_BYTES + 1)
    if len(raw) > _MAX_CONFIG_BYTES:
        raise ValueError("the operator network file is too large")
    entries = [line.partition("#")[0].strip() for line in raw.decode().splitlines()]
    networks = [str(ip_network(entry)) for entry in entries if entry]
    if not networks:
        raise ValueError("the operator network file names no network")
    return networks


def live_crawler(scope: CrawlScope, operator_networks: Path, *,
                 limits: CrawlLimits | None = None,
                 cancelled: Callable[[], bool] = lambda: False,
                 local_networks: Callable[[], Iterable[str]] = attached_networks,
                 ) -> Crawler:
    """Build a crawler with real name resolution and network access."""
    denied = [*read_operator_networks(operator_networks), *local_networks()]
    reader = IsolatedReader()
    reader.verify()
    return Crawler(scope, DirectTransport(), SystemResolver(), reader, limits=limits,
                   egress=EgressPolicy(denied), cancelled=cancelled)
