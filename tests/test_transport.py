"""The direct transport against real loopback sockets, honest and hostile."""
import ast
import gzip
import random
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import suppress
from pathlib import Path
from unittest.mock import patch

from crawling.egress import Destination, EgressDenied, EgressPolicy
from crawling.job import (REQUEST_HEADERS, Crawler, CrawlLimits, CrawlScope,
                          Response, TransportError)
from crawling.urls import parse_url
from test_crawl_job import article
from transports.direct import DirectTransport
from transports.live import (NotReady, SystemResolver, attached_networks, live_crawler,
                             read_operator_networks)
from workers.client import IsolatedReader

ROOT = Path(__file__).resolve().parents[1]
LOOPBACK = "127.0.0.1"
OK = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n"


class Server:
    """A loopback server that runs one function per accepted connection."""

    def __init__(self, handler, context=None):
        self.handler = handler
        self.context = context
        self.received = []
        self.stopping = threading.Event()
        self.listener = socket.create_server((LOOPBACK, 0))
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stopping.set()
        with suppress(OSError):
            self.listener.shutdown(socket.SHUT_RDWR)
        self.listener.close()
        self.thread.join(5)

    def _serve(self):
        while not self.stopping.is_set():
            try:
                channel, _ = self.listener.accept()
            except OSError:
                return
            with channel, suppress(OSError):
                channel.settimeout(5)
                if self.context:
                    channel = self.context.wrap_socket(channel, server_side=True)
                with channel:
                    self.handler(self, channel)

    def read_request(self, channel):
        data = b""
        while b"\r\n\r\n" not in data and (part := channel.recv(65_536)):
            data += part
        self.received.append(data)
        return data

    def drip(self, channel, data, pause=0.05):
        for index in range(len(data)):
            if self.stopping.wait(pause):
                return
            channel.sendall(data[index:index + 1])


def replying(*parts):
    def handler(server, channel):
        server.read_request(channel)
        for part in parts:
            channel.sendall(part)
    return handler


def fetch(server, *, scheme="http", path="/", max_bytes=10_000, timeout=5.0,
          transport=None, host="example.com"):
    url = parse_url(f"{scheme}://{host}:{server.port}{path}")
    return (transport or DirectTransport()).get(
        Destination(host, server.port, LOOPBACK), url, REQUEST_HEADERS,
        max_bytes, timeout)


class TransportCase(unittest.TestCase):
    def assert_fails(self, reason, handler, *, context=None, **options):
        started = time.monotonic()
        with Server(handler, context) as server:
            with self.assertRaises(TransportError) as caught:
                fetch(server, **options)
            elapsed = time.monotonic() - started
        accepted = (reason,) if isinstance(reason, str) else reason
        self.assertIn(caught.exception.reason, accepted)
        return elapsed


class ExchangeTests(TransportCase):
    def test_request_is_exact_and_names_are_never_resolved(self):
        with (Server(replying(OK + b"Content-Length: 2\r\n\r\nhi")) as server,
              patch("socket.getaddrinfo", side_effect=AssertionError),
              patch("socket.gethostbyname", side_effect=AssertionError)):
            reply = fetch(server, path="/a%20b?q=1")
        self.assertEqual((reply.status, reply.body, reply.peer_address),
                         (200, b"hi", LOOPBACK))
        lines = server.received[0].decode().split("\r\n")
        self.assertEqual(lines, [
            "GET /a%20b?q=1 HTTP/1.1", f"Host: example.com:{server.port}",
            *(f"{name}: {value}" for name, value in REQUEST_HEADERS.items()),
            "Connection: close", "", ""])

    def test_body_framings(self):
        for framing in (b"Content-Length: 5\r\n\r\nhello",
                        b"Transfer-Encoding: chunked\r\n\r\n2\r\nhe\r\n3\r\nllo\r\n0\r\n\r\n",
                        b"\r\nhello"):
            with self.subTest(framing=framing), Server(replying(OK + framing)) as server:
                self.assertEqual(fetch(server).body, b"hello")

    def test_the_peer_is_known_before_anything_is_sent(self):
        with Server(replying(OK + b"Content-Length: 2\r\n\r\nhi")) as server:
            asked = []

            class Leaving(socket.socket):
                def getpeername(self):
                    asked.append(bool(server.received))
                    return super().getpeername()
            with patch("transports.direct.socket.socket", Leaving):
                reply = fetch(server)
        self.assertEqual((reply.peer_address, asked), (LOOPBACK, [False]))

    def test_redirects_are_returned_not_followed(self):
        reply = b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\nContent-Length: 0\r\n\r\n"
        with Server(replying(reply)) as server:
            result = fetch(server)
        self.assertEqual((result.status, result.headers["location"]),
                         (302, "http://127.0.0.1/"))
        self.assertEqual(len(server.received), 1)

    def test_proxy_settings_are_ignored(self):
        environment = {"http_proxy": "http://127.0.0.1:9", "ALL_PROXY": "http://127.0.0.1:9"}
        with (patch.dict("os.environ", environment),
              Server(replying(OK + b"Content-Length: 0\r\n\r\n")) as server):
            self.assertEqual(fetch(server).status, 200)

    def test_repeated_headers(self):
        with Server(replying(OK + b"X-Robots-Tag: noindex\r\nX-Robots-Tag: nofollow\r\n"
                             b"Content-Type: text/html\r\nContent-Length: 0\r\n\r\n")) as server:
            headers = fetch(server).headers
        self.assertEqual(headers["x-robots-tag"], "noindex, nofollow")
        self.assertEqual(headers["content-type"], "text/html")
        for name in (b"Content-Type: text/plain", b"Location: /a\r\nLocation: /b",
                     b"Content-Length: 1\r\nContent-Length: 2"):
            with self.subTest(name=name):
                self.assert_fails("protocol_error", replying(OK + name + b"\r\n\r\nx"))

    def test_destination_must_belong_to_the_url(self):
        url = parse_url("https://example.com/")
        for destination in (Destination("other.com", 443, LOOPBACK),
                            Destination("example.com", 444, LOOPBACK)):
            with self.assertRaises(ValueError):
                DirectTransport().get(destination, url, {}, 10, 1)


class HostileServerTests(TransportCase):
    def test_oversized_bodies(self):
        def endless(prefix, part):
            def handler(server, channel):
                server.read_request(channel)
                channel.sendall(prefix)
                while not server.stopping.is_set():
                    channel.sendall(part)
            return handler
        chunked = OK + b"Transfer-Encoding: chunked\r\n\r\n"
        for name, handler in {
            "declared": replying(OK + b"Content-Length: 99999999999\r\n\r\n"),
            "one over": replying(OK + b"Content-Length: 10001\r\n\r\n" + b"x" * 10_001),
            "undeclared": endless(OK + b"\r\n", b"x" * 4_096),
            "chunked": endless(chunked, b"1000\r\n" + b"x" * 4_096 + b"\r\n"),
            "tiny chunks": endless(chunked, b"1;" + b"p" * 200 + b"\r\nx\r\n"),
        }.items():
            with self.subTest(name=name):
                self.assertLess(self.assert_fails("body_too_large", handler), 3)
        # Newer Python patch releases stop these two in the HTTP parser; older
        # ones reach the size limit. Either way the reply is refused quickly.
        for name, handler in {
            "trailer": endless(chunked + b"0\r\n", b"a: b\r\n"),
            "interim": endless(b"", b"HTTP/1.1 100 Continue\r\n\r\n"),
        }.items():
            with self.subTest(name=name):
                reasons = ("body_too_large", "protocol_error")
                self.assertLess(self.assert_fails(reasons, handler), 3)
        with Server(replying(OK + b"Content-Length: 10000\r\n\r\n" + b"x" * 10_000)) as server:
            self.assertEqual(len(fetch(server).body), 10_000)

    def test_one_deadline_covers_every_slow_phase(self):
        def silent(server, channel):
            server.stopping.wait(5)

        def slow_headers(server, channel):
            server.read_request(channel)
            server.drip(channel, OK * 50)

        def slow_body(server, channel):
            server.read_request(channel)
            channel.sendall(OK + b"Content-Length: 900\r\n\r\n")
            server.drip(channel, b"x" * 900)
        for handler in (silent, slow_headers, slow_body):
            with self.subTest(handler=handler.__name__):
                elapsed = self.assert_fails("timeout", handler, timeout=0.6)
                self.assertGreater(elapsed, 0.5)
                self.assertLess(elapsed, 1.5)
        self.assert_fails("timeout", silent, scheme="https", timeout=0.4)
        for timeout in (0, -1):
            self.assert_fails("timeout", silent, timeout=timeout)

    def test_malformed_replies(self):
        for raw in (b"", b"garbage\r\n\r\n", b"HTTP/1.1 abc OK\r\n\r\n",
                    b"HTTP/1.1 200 OK\r\n" + b"X: y\r\n" * 500 + b"\r\n",
                    b"HTTP/1.1 200 " + b"x" * 80_000 + b"\r\n\r\n",
                    OK + b"Content-Length: 9\r\n\r\nshort",
                    OK + b"Transfer-Encoding: chunked\r\n\r\n5\r\nhe",
                    OK + b"Transfer-Encoding: chunked\r\n\r\nzz\r\nhe\r\n"):
            with self.subTest(raw=raw[:40]):
                self.assert_fails("protocol_error", replying(raw), max_bytes=100_000)

    def test_refused_connection(self):
        with Server(replying()) as server:
            pass
        with self.assertRaises(TransportError) as caught:
            fetch(server)
        self.assertEqual(caught.exception.reason, "connection_failed")

    def test_fuzzed_replies_only_fail_in_known_ways(self):
        rng = random.Random(20261222)
        valid = OK + b"Transfer-Encoding: chunked\r\n\r\n2\r\nhe\r\n3\r\nllo\r\n0\r\n\r\n"
        replies = [rng.randbytes(rng.randint(1, 300)) for _ in range(100)]
        for _ in range(300):
            damaged = bytearray(valid)
            for _ in range(rng.randint(1, 6)):
                damaged[rng.randrange(len(damaged))] = rng.randrange(256)
            replies.append(bytes(damaged))
        pending = iter(replies)

        def handler(server, channel):
            server.read_request(channel)
            channel.sendall(next(pending))
        outcomes = set()
        with Server(handler) as server:
            for _ in replies:
                try:
                    outcomes.add(fetch(server, timeout=2).status)
                except TransportError as error:
                    outcomes.add(error.reason)
        self.assertIn("protocol_error", outcomes)
        self.assertNotIn("timeout", outcomes)


class TlsTests(TransportCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        folder = Path(cls.folder.name)
        config = folder / "openssl.cnf"
        config.write_text("[req]\ndistinguished_name=dn\n[dn]\n")

        def openssl(*arguments):
            subprocess.run(["openssl", *map(str, arguments)], check=True, timeout=30,
                           capture_output=True, env={"OPENSSL_CONF": str(config)})

        def issue(name, host, days):
            openssl("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-nodes", "-subj", f"/CN={host}", "-keyout", folder / f"{name}.key",
                    "-out", folder / f"{name}.csr")
            (folder / "ext").write_text(f"subjectAltName=DNS:{host}\n"
                                       "authorityKeyIdentifier=keyid\n")
            openssl("x509", "-req", "-in", folder / f"{name}.csr", "-CA", folder / "ca.pem",
                    "-CAkey", folder / "ca.key", "-CAcreateserial", "-days", days,
                    "-extfile", folder / "ext", "-out", folder / f"{name}.pem")
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(folder / f"{name}.pem", folder / f"{name}.key")
            return context
        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                "-nodes", "-subj", "/CN=Synthetic test CA", "-days", 2,
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign",
                "-keyout", folder / "ca.key", "-out", folder / "ca.pem")
        # Newer versions of OpenSSL refuse an end in the past, so let this one run out.
        cls.expired = issue("expired", "example.com", 0)
        ended = time.time()
        cls.valid = issue("valid", "example.com", 2)
        cls.other = issue("other", "other.com", 2)
        time.sleep(max(0.0, ended + 1.5 - time.time()))
        cls.transport = DirectTransport(
            ssl.create_default_context(cafile=str(folder / "ca.pem")))

    def test_verified_by_name_while_connected_by_address(self):
        names = []
        self.valid.sni_callback = lambda channel, name, context: names.append(name)
        with Server(replying(OK + b"Content-Length: 2\r\n\r\nhi"), self.valid) as server:
            reply = fetch(server, scheme="https", transport=self.transport)
        self.assertEqual((reply.body, reply.peer_address), (b"hi", LOOPBACK))
        self.assertEqual(names, ["example.com"])

    def test_untrustworthy_certificates_send_no_request(self):
        for name, context, transport in (
            ("other name", self.other, self.transport),
            ("expired", self.expired, self.transport),
            ("unknown issuer", self.valid, DirectTransport()),
        ):
            with self.subTest(name=name), Server(replying(OK + b"\r\n"), context) as server:
                with self.assertRaises(TransportError) as caught:
                    fetch(server, scheme="https", transport=transport)
                self.assertEqual(caught.exception.reason, "tls_failed")
            self.assertEqual([data for data in server.received if data], [])

    def test_plain_http_on_a_tls_port(self):
        def handler(server, channel):
            channel.recv(1_000)
            channel.sendall(OK + b"\r\n")
        self.assert_fails("tls_failed", handler, scheme="https", transport=self.transport)

    def test_verification_cannot_be_disabled(self):
        no_name = ssl.create_default_context()
        no_name.check_hostname = False
        unverified = ssl.create_default_context()
        unverified.check_hostname = False
        unverified.verify_mode = ssl.CERT_NONE
        for context in (no_name, unverified):
            with self.assertRaises(ValueError):
                DirectTransport(context)

    def test_whole_crawl_over_tls(self):
        site = {"/robots.txt": (b"text/plain", b"User-agent: *\nDisallow: /private"),
                "/": (b"text/html", article("garden", "/a", "/private", "/big", "/go")),
                "/a": (b"text/html", article("river")),
                "/big": (b"text/html", b"x" * 600_000)}

        def handler(server, channel):
            path = server.read_request(channel).split(b" ")[1].decode()
            if path == "/go":
                channel.sendall(b"HTTP/1.1 302 Found\r\nLocation: https://127.0.0.1/\r\n"
                                b"Content-Length: 0\r\n\r\n")
                return
            kind, body = site[path]
            packed = body if path == "/big" else gzip.compress(body)
            coding = b"" if path == "/big" else b"Content-Encoding: gzip\r\n"
            channel.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: " + kind + b"\r\n" + coding
                            + b"Content-Length: %d\r\n\r\n" % len(packed) + packed)
        with (Server(handler, self.valid) as server,
              patch("crawling.egress.is_public_address", lambda address: str(address) == LOOPBACK)):
            scope = CrawlScope(frozenset({"example.com"}), ports=frozenset({server.port}))
            report = Crawler(scope, self.transport, lambda host: [LOOPBACK], IsolatedReader(),
                             limits=CrawlLimits(min_delay=0.5, max_seconds=30),
                             ).run([f"https://example.com:{server.port}/"])
        paths = [data.split(b" ")[1].decode() for data in server.received]
        self.assertEqual(paths, ["/robots.txt", "/", "/a", "/big", "/go"])
        self.assertEqual([outcome.reason for outcome in report.outcomes],
                         ["extracted", "extracted", "robots_disallowed", "body_too_large",
                          "redirect_ip_literal_host"])
        self.assertIn("synthetic river record", report.pages[1].text)


class LiveAssemblyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "networks.txt"
        self.scope = CrawlScope(frozenset({"example.com"}))

    def write(self, text):
        self.path.write_text(text)
        return self.path

    def test_operator_file_is_required_and_strict(self):
        with self.assertRaises(FileNotFoundError):
            live_crawler(self.scope, self.path)
        for text in ("", "# nothing\n\n", "not-a-network", "93.184.215.14/24",
                     "93.184.215.14\n" + "#" * 70_000):
            with self.subTest(text=text[:20]), self.assertRaises(ValueError):
                live_crawler(self.scope, self.write(text))
        self.assertEqual(
            read_operator_networks(self.write("# mine\n93.184.215.0/24 # web\n2606:4700::1\n")),
            ["93.184.215.0/24", "2606:4700::1/128"])

    def test_the_document_sandbox_is_required(self):
        with (patch("transports.live.IsolatedReader.verify", side_effect=RuntimeError),
              self.assertRaises(RuntimeError)):
            live_crawler(self.scope, self.write("93.184.215.0/24"),
                         local_networks=lambda: ["8.8.4.4/32"])
        known = {}
        with patch("transports.live.Crawler") as crawler:
            live_crawler(self.scope, self.write("93.184.215.0/24"), known=known.get,
                         local_networks=lambda: ["8.8.4.4/32"])
        self.assertEqual(crawler.call_args.kwargs["known"], known.get)
        self.assertIsInstance(crawler.call_args.args[3], IsolatedReader)
        self.assertEqual(crawler.call_args.kwargs["sitemap_reader"],
                         crawler.call_args.args[3].sitemap)

    @patch("transports.live.IsolatedReader.verify", new=lambda reader: None)
    def test_no_request_reaches_owned_or_attached_networks(self):
        for answer in ("93.184.215.14", "8.8.4.4", "127.0.0.1", "169.254.169.254",
                       "10.1.2.3", "2606:4700::9"):
            crawler = live_crawler(
                self.scope, self.write("93.184.215.0/24"),
                local_networks=lambda: ["8.8.4.4/32", "2606:4700::/64"])
            family = socket.AF_INET6 if ":" in answer else socket.AF_INET
            found = [(family, socket.SOCK_STREAM, 6, "", (answer, 0))]
            with (self.subTest(answer=answer),
                  patch("transports.live.socket.getaddrinfo", return_value=found),
                  patch("transports.direct.socket.socket", side_effect=AssertionError)):
                report = crawler.run(["https://example.com/"])
                self.assertEqual(report.robots_failures,
                                 {"https://example.com": "address_not_public"})

    def look_up(self, *, body=b"ip=8.8.4.4", status=200, answers=("93.184.215.14",),
                local=("192.168.0.0/24", "2606:4700::/64"), url=True, crawl=False):
        lookup = parse_url("https://address.example.com/trace") if url else None
        sent = []

        def reply(transport, destination, target, headers, max_bytes, timeout):
            sent.append((destination.address, target.url, dict(headers)))
            return Response(status, {}, body, destination.address)
        with (patch("transports.live.IsolatedReader.verify", new=lambda reader: None),
              patch("transports.live.SystemResolver.__call__", new=lambda _, host: list(answers)),
              patch("transports.live.DirectTransport.get", new=reply)):
            try:
                crawler = live_crawler(self.scope, self.write("93.184.216.0/24"),
                                       address_lookup=lookup, local_networks=lambda: local)
                if crawl:
                    answers = ("8.8.4.4",)
                    return crawler.run(["https://example.com/"]).robots_failures, sent
            except NotReady as error:
                return str(error), sent
        return None, sent

    def test_the_shared_address_is_never_crawled(self):
        failures, sent = self.look_up(crawl=True)
        self.assertEqual(failures, {"https://example.com": "address_not_public"})
        self.assertEqual(len(sent), 1)

    def test_a_shared_address_is_looked_up(self):
        self.assertEqual(self.look_up(), (None, [
            ("93.184.215.14", "https://address.example.com/trace", {})]))
        self.assertIsNone(self.look_up(body=b"fl=1\nip=8.8.4.4\nts=2\n")[0])
        self.assertIsNone(self.look_up(body=b"8.8.4.4\n")[0])
        self.assertIsNone(self.look_up(answers=("2606:4700::9", "93.184.215.14"))[0])

    def test_a_shared_address_needs_a_lookup(self):
        message, sent = self.look_up(url=False)
        self.assertIn("Name an address lookup", message)
        self.assertEqual(sent, [])
        self.assertEqual(self.look_up(local=("8.8.4.4/32",)), (None, []))

    def test_a_failed_or_odd_lookup_is_not_ready(self):
        for options in ({"body": b""}, {"body": b"\xff"}, {"body": b"<html>"},
                        {"body": b"8.8.4.4 8.8.4.5"}, {"body": b"ip=8.8.4.4 ip=8.8.4.4"},
                        {"body": b"ip=192.168.0.7"}, {"body": b"ip=2606:4700::1"},
                        {"status": 500}, {"answers": ("2606:4700::9",)},
                        {"answers": ("192.168.0.1",)}):
            with self.subTest(options=options):
                self.assertIn("The address lookup", self.look_up(**options)[0])

    def test_attached_networks_include_loopback(self):
        networks = attached_networks()
        self.assertIn("127.0.0.0/8", networks)
        with self.assertRaises(EgressDenied):
            EgressPolicy(networks).admit("example.com", 443, lambda host: ["127.0.0.1"])

    def test_resolver_uses_the_exact_name_and_drops_repeats(self):
        found = [(socket.AF_INET, 1, 6, "", ("93.184.215.14", 0))] * 3
        with patch("transports.live.socket.getaddrinfo", return_value=found) as lookup:
            self.assertEqual(SystemResolver()("example.com"), ["93.184.215.14"])
        self.assertEqual(lookup.call_args.args[0], "example.com.")

    def test_resolver_failures_are_bounded(self):
        for error in (socket.gaierror(), UnicodeError()):
            with (patch("transports.live.socket.getaddrinfo", side_effect=error),
                  self.assertRaises(OSError)):
                SystemResolver()("example.com")
        release = threading.Event()
        self.addCleanup(release.set)

        def stalled(*arguments, **options):
            release.wait(5)
            return []
        with patch("transports.live.socket.getaddrinfo", side_effect=stalled):
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                SystemResolver(timeout=0.2)("example.com")
            self.assertLess(time.monotonic() - started, 1)


class NetworkBoundaryTests(unittest.TestCase):
    def test_only_transports_may_reach_the_network(self):
        network = {"asyncio", "http", "requests", "socket", "socketserver", "ssl", "urllib3"}
        listening = {"http", "socket", "socketserver"}
        permitted = {"cli/crawl.py": {"transports.live"}, "cli/web.py": {"transports.provider"},
                     # Builds a crawler to see whether crawls can start, and never runs it.
                     "cli/setup.py": {"transports.live"},
                     # These may listen. They can do that and nothing else.
                     "serving/http.py": listening, "api/server.py": listening,
                     "webapp/server.py": listening}
        for folder in ("adapters", "api", "cli", "crawling", "crawls", "federation", "library",
                       "serving", "webapp", "workers"):
            for path in (ROOT / folder).glob("*.py"):
                allowed = permitted.get(f"{folder}/{path.name}", set())
                for node in ast.walk(ast.parse(path.read_text())):
                    names = ([alias.name for alias in node.names]
                             if isinstance(node, ast.Import) else
                             [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                    names = [name for name in names
                             if name not in allowed and name.partition(".")[0] not in allowed]
                    for name in names:
                        with self.subTest(file=str(path.relative_to(ROOT)), module=name):
                            self.assertNotIn(name.partition(".")[0], network | {"transports"})
                            self.assertNotEqual(name, "urllib.request")


if __name__ == "__main__":
    unittest.main()
