"""Assemble a crawler that may use the network. This is the only entry point.

Private infrastructure is excluded in three ways: non-public addresses are
always denied, networks this host is attached to are denied automatically, and
the operator must supply a private file naming every other network they own.
Without that file no live crawler can be built. A host without a public IPv4
address shares one with its local network, and that address can change at any
time, so it is looked up for each crawler and denied as well. Documents are always read in the
sandboxed worker, and assembly fails on a host that cannot run it.
"""
from __future__ import annotations

import json
import socket
import subprocess
from collections.abc import Callable, Iterable
from ipaddress import IPv4Address, ip_interface, ip_network
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread

from crawling.egress import (EgressDenied, EgressPolicy, Resolver,
                             is_public_address)
from crawling.freshness import Known
from crawling.job import (Crawler, CrawlLimits, CrawlScope, Outcome,
                          TransportError)
from crawling.urls import CrawlUrl
from transports.direct import DirectTransport
from workers.client import IsolatedReader

_IP_COMMAND = "/usr/bin/ip"
_MAX_CONFIG_BYTES = 64 * 1024
_MAX_LOOKUP_BYTES = 4 * 1024


class NotReady(Exception):
    """This host is not set up for live crawls; the message says what to do."""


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


def shares_address(networks: Iterable[str]) -> bool:
    """Whether a host in these networks has no public IPv4 address of its own."""
    return not any(network.version == 4 and is_public_address(network.network_address)
                   for network in map(ip_network, networks))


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


def shared_address(url: CrawlUrl, egress: EgressPolicy, resolver: Resolver,
                   transport: DirectTransport) -> IPv4Address:
    """Ask ``url`` which public IPv4 address this host's requests come from.

    The reply is either the address alone or lines with one ``ip=`` entry.
    """
    def ipv4_only(host: str) -> list[str]:
        return [answer for answer in resolver(host) if ":" not in answer]

    try:
        destination = egress.admit(url.host, url.port, ipv4_only)
        reply = transport.get(destination, url, {}, _MAX_LOOKUP_BYTES, 15.0)
        lines = reply.body.decode("ascii").split()
        named = [line[3:] for line in lines if line.startswith("ip=")]
        (value,) = named or lines
        address = IPv4Address(value)
    except (EgressDenied, TransportError) as error:
        raise NotReady(f"The address lookup failed: {error.reason}.") from None
    except ValueError:
        raise NotReady("The address lookup gave an unexpected answer.") from None
    if reply.status != 200 or not is_public_address(address):
        raise NotReady("The address lookup gave an unexpected answer.")
    return address


def live_crawler(scope: CrawlScope, operator_networks: Path, *,
                 address_lookup: CrawlUrl | None = None,
                 limits: CrawlLimits | None = None,
                 known: Callable[[str], Known | None] = lambda url: None,
                 cancelled: Callable[[], bool] = lambda: False,
                 progress: Callable[[Outcome], None] = lambda outcome: None,
                 local_networks: Callable[[], Iterable[str]] = attached_networks,
                 ) -> Crawler:
    """Build a crawler with real name resolution and network access."""
    owned = read_operator_networks(operator_networks)
    attached = list(local_networks())
    egress = EgressPolicy([*owned, *attached])
    resolver, transport = SystemResolver(), DirectTransport()
    if shares_address(attached):
        if address_lookup is None:
            raise NotReady("This host shares a public address with its network. "
                           "Name an address lookup so that it can be excluded.")
        address = shared_address(address_lookup, egress, resolver, transport)
        egress = EgressPolicy([*owned, *attached, str(address)])
    reader = IsolatedReader()
    reader.verify()
    return Crawler(scope, transport, resolver, reader, limits=limits, egress=egress,
                   sitemap_reader=reader.sitemap, known=known, cancelled=cancelled,
                   progress=progress)
