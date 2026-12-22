"""Destination admission: which network address a crawl may connect to.

Every request resolves its host again, every returned address must be public,
and the transport receives one pinned address instead of a name. A name whose
answer changes between the check and the connection therefore has no effect.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from ipaddress import (IPv4Address, IPv4Network, IPv6Address, IPv6Network,
                       ip_address, ip_network)

MAX_ANSWERS = 32

Address = IPv4Address | IPv6Address
Network = IPv4Network | IPv6Network
Resolver = Callable[[str], Sequence[str]]

# The tables are explicit because ``ipaddress.is_global`` differs between
# Python patch releases. Source: IANA special-purpose address registries.
_DENIED_V4 = tuple(IPv4Network(block) for block in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
    "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24",
    "192.31.196.0/24", "192.52.193.0/24", "192.88.99.0/24", "192.168.0.0/16",
    "192.175.48.0/24", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "224.0.0.0/4", "240.0.0.0/4",
    "168.63.129.16/32",  # cloud platform endpoint inside public space
))
# IPv6 is an allowlist: global unicast only. Loopback, link-local, unique
# local, multicast, IPv4-mapped and NAT64 forms are all outside this block.
_GLOBAL_V6 = IPv6Network("2000::/3")
_DENIED_V6 = tuple(IPv6Network(block) for block in (
    "2001::/23", "2001:db8::/32", "2002::/16", "2620:4f:8000::/48",
    "3fff::/20",
))


class EgressDenied(Exception):
    """The destination is not admissible; ``reason`` is a stable code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Destination:
    """The only address a transport may connect to for one request."""
    host: str
    port: int
    address: str


def is_public_address(address: Address) -> bool:
    if isinstance(address, IPv4Address):
        return not any(address in block for block in _DENIED_V4)
    return (address.scope_id is None and address in _GLOBAL_V6
            and not any(address in block for block in _DENIED_V6))


class EgressPolicy:
    """Admit public destinations, minus networks the operator denies.

    Operators should deny the public addresses of their own infrastructure:
    those are globally routable, so no generic rule can recognize them.
    """

    def __init__(self, denied_networks: Iterable[str] = ()) -> None:
        self._denied: tuple[Network, ...] = tuple(
            ip_network(network) for network in denied_networks)

    def _permits(self, address: Address) -> bool:
        return is_public_address(address) and not any(
            address.version == network.version and address in network
            for network in self._denied)

    def admit(self, host: str, port: int, resolver: Resolver) -> Destination:
        """Resolve ``host`` now and pin one address, or raise."""
        try:
            answers = list(resolver(host))
        except OSError:
            raise EgressDenied("resolution_failed") from None
        if not answers:
            raise EgressDenied("resolution_failed")
        if len(answers) > MAX_ANSWERS:
            raise EgressDenied("too_many_answers")
        try:
            addresses = [ip_address(answer) for answer in answers]
        except ValueError:
            raise EgressDenied("invalid_answer") from None
        # One private answer rejects the whole set: mixed public and private
        # answers are how DNS rebinding is usually delivered.
        if not all(self._permits(address) for address in addresses):
            raise EgressDenied("address_not_public")
        return Destination(host, port, str(addresses[0]))

    @staticmethod
    def verify_peer(destination: Destination, peer: str) -> None:
        """Confirm the transport connected to the pinned address."""
        try:
            matches = ip_address(peer) == ip_address(destination.address)
        except ValueError:
            matches = False
        if not matches:
            raise EgressDenied("peer_mismatch")
