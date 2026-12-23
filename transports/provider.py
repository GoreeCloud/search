"""Ask the one web search service that the owner has set.

This is no crawler: the address comes from the settings, never from a page, so
the service may be on a private network. Certificates are always verified,
redirects are refused, and one deadline and one size limit cover the exchange.
"""
from __future__ import annotations

from collections.abc import Sequence
from ipaddress import ip_address
from urllib.parse import urlencode

from crawling.content import ContentRejected, decode_body
from crawling.egress import Destination, Resolver
from crawling.job import TransportError
from crawling.robots import PRODUCT_TOKEN
from crawling.urls import CrawlUrl, parse_url
from federation.answer import ProviderError, WebAnswer, read_answer
from transports.direct import DirectTransport
from transports.live import SystemResolver

MAX_ANSWER_BYTES = 4 * 1024 * 1024
SECONDS = 10.0
_HEADERS = {
    "user-agent": f"{PRODUCT_TOKEN}/0.1 (+https://github.com/GoreeCloud/search)",
    "accept": "application/json", "accept-encoding": "gzip",
    "content-type": "application/x-www-form-urlencoded",
}


class WebSearch:
    """A SearXNG server. Asking it sends the words to the engines it uses."""

    def __init__(self, service: str, language: str, *, engines: str | None = None,
                 address: str | None = None,
                 transport: DirectTransport | None = None,
                 resolver: Resolver | None = None) -> None:
        base = parse_url(service)
        if base.scheme != "https" or base.query:
            raise ValueError("the web search service needs a plain https:// address")
        self._url = CrawlUrl(base.scheme, base.host, base.port,
                             base.path.rstrip("/") + "/search", "")
        self._fields = {"format": "json", "language": language}
        if engines is None:
            self._fields["categories"] = "general"
        else:
            # Named engines are asked even if the service leaves them out by default.
            self._fields["engines"] = ",".join(name.strip() for name in engines.split(","))
        self._transport = transport or DirectTransport()
        if address is not None:
            # The certificate still has to prove the name of the service.
            known = str(ip_address(address))
            self._resolver: Resolver = lambda host: [known]
        else:
            self._resolver = resolver or SystemResolver(5.0)

    @property
    def service(self) -> str:
        return self._url.host

    def ask(self, query: str, page: int = 1, *,
            engines: Sequence[str] | None = None) -> WebAnswer:
        """Return web results, or raise :class:`ProviderError`.

        ``engines`` names some of the engines from the settings for this time.
        """
        fields = {**self._fields, "q": query, "pageno": page}
        if engines is not None:
            fields["engines"] = ",".join(engines)
        form = urlencode(fields).encode("ascii")
        try:
            addresses = self._resolver(self._url.host)
            reply = self._transport.post(
                Destination(self._url.host, self._url.port, addresses[0]), self._url,
                _HEADERS, form, MAX_ANSWER_BYTES, SECONDS)
            if reply.status != 200:
                raise ProviderError(f"status_{reply.status}")
            return read_answer(decode_body(
                reply.body, reply.headers.get("content-encoding", ""), MAX_ANSWER_BYTES))
        except (TransportError, ContentRejected) as error:
            raise ProviderError(error.reason) from None
        except (OSError, IndexError):
            raise ProviderError("resolution_failed") from None
