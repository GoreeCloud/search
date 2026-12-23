"""The API against its contract, in memory and over real loopback connections."""
import contextlib
import http.client
import io
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import weakref
from pathlib import Path
from unittest.mock import patch

from api import operations, server
from api.keys import KeyFile, KeysError
from api.operations import CONTRACT, Api
from cli.main import main
from library.records import Harvest
from library.store import Library
from serving import http as serving
from serving.http import Request
from test_library import LATE, record

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads(CONTRACT.read_text())
MARKUP = "<script>alert(1)</script> & river \u2028 \u202e caf\u00e9 \U0001f33f"
TYPES = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool,
         "null": type(None)}


def mismatch(value, schema, at="$"):
    """Return why ``value`` does not follow ``schema``, or ``None``."""
    if "$ref" in schema:
        found = SPEC
        for part in schema["$ref"].removeprefix("#/").split("/"):
            found = found[part]
        return mismatch(value, found, at)
    if "const" in schema and value != schema["const"]:
        return f"{at}: not {schema['const']}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{at}: {value} is not listed"
    if kinds := schema.get("type"):
        kinds = kinds if type(kinds) is list else [kinds]
        if type(value) not in [TYPES[kind] for kind in kinds]:
            return f"{at}: is {type(value).__name__}"
    if type(value) is dict and "properties" in schema:
        if missing := set(schema["required"]) - value.keys():
            return f"{at}: misses {missing}"
        if extra := value.keys() - schema["properties"].keys():
            return f"{at}: has {extra}"
        for name, item in value.items():
            if why := mismatch(item, schema["properties"][name], f"{at}.{name}"):
                return why
    if type(value) is list:
        if len(value) > schema.get("maxItems", len(value)):
            return f"{at}: too long"
        for number, item in enumerate(value):
            if why := mismatch(item, schema["items"], f"{at}[{number}]"):
                return why
    if type(value) is int and value < schema.get("minimum", value):
        return f"{at}: too small"
    if type(value) is str and "pattern" in schema and not re.search(schema["pattern"], value):
        return f"{at}: has another form"
    return None


def answer_schema(method, target, status):
    for template, path in SPEC["paths"].items():
        pattern = re.sub(r"\\\{\w+\\\}", "[^/]+", re.escape(template))
        if re.fullmatch(pattern, target) and method.lower() in path:
            found = path[method.lower()]["responses"][str(status)]
            if "$ref" in found:
                found = SPEC["components"]["responses"][found["$ref"].rpartition("/")[2]]
            return found["content"]["application/json"]["schema"]
    return SPEC["components"]["schemas"]["Error"]


class ApiCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.library = Library(self.folder / "library")
        for name, records in {
            "family": [record(1, "The garden has a river.", "Garden"),
                       record(2, "The river bank. " + MARKUP, MARKUP[:20]),
                       record(3, "Rivers again.")],
            "private": [record(1, "The secret river.", "Secret")], "empty": [],
        }.items():
            with self.library.open(name, create=True) as collection:
                collection.add(Harvest(tuple(records), (), LATE))
        self.keys = KeyFile(self.folder / "keys/api-keys.json")
        self.key = self.keys.add("notes", ["family", "empty", "gone"])
        self.time = 0.0
        self.api = Api(self.library, self.keys, frozenset({"127.0.0.1:1"}), revision="a" * 40,
                       clock=lambda: self.time)

    def ask(self, method, target, body=None, *, key=None, headers=None):
        given = {"host": "127.0.0.1:1", "authorization": f"Bearer {key or self.key}",
                 "content-type": "application/json", **(headers or {})}
        content = body if type(body) is bytes else json.dumps(body).encode()
        answer = self.api.answer(Request(method, target, given, lambda: content))
        self.assertIsNone(mismatch(answer.body, answer_schema(method, target, answer.status)))
        return answer

    def search(self, query, name="family", **fields):
        return self.ask("POST", f"/v1/collections/{name}/search", {"query": query, **fields})

    def assert_code(self, answer, status, code):
        self.assertEqual((answer.status, answer.body["error"]["code"]), (status, code))


class ContractTests(ApiCase):
    def test_every_operation(self):
        self.assertEqual(self.ask("GET", "/v1").body["revision"], "a" * 40)
        self.assertEqual(self.ask("GET", "/v1/openapi.json").body, SPEC)
        self.assertEqual(self.ask("GET", "/v1/collections").body, {"collections": [
            {"name": "empty", "pages": 0}, {"name": "family", "pages": 3}]})
        found = self.search("river").body
        self.assertEqual((found["total"], found["next_offset"]), (3, None))
        page = self.ask("GET", f"/v1/collections/family/documents/{found['results'][0]['id']}")
        self.assertEqual(page.body["url"], found["results"][0]["url"])
        self.assertEqual(page.body["sha256"], record(1, page.body["text"]).sha256)

    def test_the_contract_is_complete(self):
        self.assertEqual(SPEC["info"]["version"], operations.API_VERSION)
        described = {(method.upper(), re.sub(r"\{\w+\}", "x", path))
                     for path, item in SPEC["paths"].items() for method in item
                     if method != "parameters"}
        served = {(method, pattern.pattern.replace("\\", "")
                   .replace("([a-z0-9-]{1,63})", "x").replace("([1-9][0-9]{0,17})", "x")
                   .replace("([0-9a-f]{32})", "x"))
                  for pattern, method, _ in self.api._routes}
        self.assertEqual(described, served)
        self.assertEqual(SPEC["security"], [{"key": []}])
        limits = SPEC["components"]["schemas"]["SearchRequest"]["properties"]
        self.assertEqual((limits["limit"]["maximum"], limits["offset"]["maximum"]),
                         (operations.MAX_RESULTS, operations.MAX_OFFSET))
        self.assertIsNotNone(mismatch({"code": 1}, SPEC["components"]["schemas"]["Error"]))

    def test_pages_of_results(self):
        seen, offset = [], 0
        while offset is not None:
            found = self.search("river", limit=1, offset=offset).body
            seen += [hit["id"] for hit in found["results"]]
            offset = found["next_offset"]
        self.assertEqual(seen, [hit["id"] for hit in self.search("river").body["results"]])
        self.assertEqual(self.search("river", offset=9).body,
                         {"total": 3, "next_offset": None, "results": []})

    def test_no_offset_is_offered_that_would_be_refused(self):
        with patch("api.operations.MAX_OFFSET", 1):
            self.assertEqual(self.search("river", limit=1).body["next_offset"], 1)
            self.assertIsNone(self.search("river", limit=1, offset=1).body["next_offset"])

    def test_changes_are_visible_at_once(self):
        with self.library.open("family") as collection:
            collection.delete(1)
        self.assertEqual(self.search("garden").body["total"], 0)
        self.assert_code(self.ask("GET", "/v1/collections/family/documents/1"), 404, "not_found")


class PermissionTests(ApiCase):
    def test_nothing_without_a_valid_key(self):
        other = self.keys.add("other", ["family"])
        self.keys.remove("other")
        for value in ("", "Bearer", "Bearer ", "Bearer x", f"Basic {self.key}", self.key,
                      f"Bearer {self.key}x", f"Bearer  {self.key}", f"Bearer {other}",
                      f"Bearer {self.key[:-1]}", "Bearer \u00e9\udcff"):
            for method, target in (("GET", "/v1"), ("GET", "/v1/openapi.json"), ("GET", "/none"),
                                   ("DELETE", "/v1"), ("GET", "/v1?x=1"),
                                   ("POST", "/v1/collections/family/search")):
                with self.subTest(value=value[:12], target=target):
                    answer = self.ask(method, target, headers={"authorization": value})
                    self.assert_code(answer, 401, "unauthorized")
                    self.assertIn("WWW-Authenticate", answer.headers)

    def test_other_collections_look_like_missing_ones(self):
        for path in ("search", "documents/1"):
            method = "POST" if path == "search" else "GET"
            answers = [self.ask(method, f"/v1/collections/{name}/{path}", {"query": "river"})
                       for name in ("private", "absent", "gone")]
            self.assertEqual({answer.status for answer in answers}, {404})
            self.assertEqual(answers[0], answers[1])
            self.assertEqual(answers[0], answers[2])
            self.assert_code(self.ask("POST", "/v1/collections/private/search", b"{"),
                             404, "not_found")
        self.assertNotIn("private", json.dumps(self.ask("GET", "/v1/collections").body))

    def test_removal_works_at_once(self):
        self.assertEqual(self.ask("GET", "/v1").status, 200)
        self.keys.remove("notes")
        self.assert_code(self.ask("GET", "/v1"), 401, "unauthorized")

    def test_only_this_host_is_answered(self):
        for host in ("", "evil.example.com", "127.0.0.1", "127.0.0.1:2", "10.0.0.1:1"):
            self.assert_code(self.ask("GET", "/v1", headers={"host": host}), 421, "wrong_host")

    def test_each_key_has_its_own_rate(self):
        other = self.keys.add("other", ["family"])
        for _ in range(operations.REQUESTS_PER_MINUTE):
            self.assertEqual(self.ask("GET", "/v1").status, 200)
        answer = self.ask("GET", "/v1")
        self.assert_code(answer, 429, "too_many_requests")
        self.assertEqual(answer.headers["Retry-After"], "60")
        self.assertEqual(self.ask("GET", "/v1", key=other).status, 200)
        self.time = 60.0
        self.assertEqual(self.ask("GET", "/v1").status, 200)


class RequestTests(ApiCase):
    def test_bodies_are_strict(self):
        target = "/v1/collections/family/search"
        for body in (b"", b"{", b"[]", b"1", b"null", b"\xff", b"[" * 9_000, {}, {"query": 1},
                     {"query": None}, {"query": "a", "x": 1}, {"query": "a", "limit": 0},
                     {"query": "a", "limit": 101}, {"query": "a", "limit": True},
                     {"query": "a", "limit": 1.0}, {"query": "a", "limit": "1"},
                     {"query": "a", "offset": -1}, {"query": "a", "offset": 10_001}):
            with self.subTest(body=str(body)[:30]):
                self.assert_code(self.ask("POST", target, body), 400, "invalid_request")
        for query in ("", "-river", "!", "a" * 513, "a " * 33):
            self.assert_code(self.search(query), 400, "invalid_query")
        for kind in ("", "text/plain", "application/x-www-form-urlencoded"):
            self.assert_code(self.ask("POST", target, {"query": "a"},
                                      headers={"content-type": kind}),
                             415, "unsupported_media_type")
        self.assertEqual(self.ask("POST", target, {"query": "river"}, headers={
            "content-type": "Application/JSON; charset=utf-8"}).status, 200)

    def test_errors_never_repeat_the_request(self):
        for answer in (self.search("private-words " * 40),
                       self.ask("POST", "/v1/collections/family/search", {"private-words": 1}),
                       self.ask("GET", "/v1/collections/private-words/documents/1")):
            self.assertNotIn("private-words", json.dumps(answer.body))

    def test_addresses_and_methods(self):
        for target in ("/", "", "/v2", "/v1/", "//v1", "/v1/collections/../x", "/V1",
                       "/v1/collections/family/documents/0", "/v1/collections/family/documents/01",
                       "/v1/collections/family/documents/x", "/v1/collections/Family/documents/1",
                       "/v1/collections/%66amily/documents/1", "/v1/collections/family",
                       "/v1/collections/family/documents/1\n", "http://127.0.0.1:1/v1",
                       "/v1/collections/family/documents/" + "9" * 19):
            with self.subTest(target=target):
                self.assert_code(self.ask("GET", target), 404, "not_found")
        self.assert_code(self.ask("GET", "/v1/collections?query=x"), 400, "invalid_request")
        self.assert_code(self.ask("GET", "/v1/collections/family/documents/" + "9" * 18),
                         404, "not_found")
        for method, target, allowed in (("POST", "/v1", "GET"), ("HEAD", "/v1", "GET"),
                                        ("DELETE", "/v1/collections/family/documents/1", "GET"),
                                        ("GET", "/v1/collections/family/search", "POST")):
            answer = self.ask(method, target)
            self.assert_code(answer, 405, "method_not_allowed")
            self.assertEqual(answer.headers["Allow"], allowed)

    def test_unreadable_collections(self):
        path = self.folder / "library/family.sqlite3"
        path.write_bytes(b"damaged" * 1_000)
        self.assert_code(self.search("river"), 503, "unavailable")
        self.assertEqual(self.ask("GET", "/v1/collections").body["collections"],
                         [{"name": "empty", "pages": 0}, {"name": "family", "pages": None}])
        (self.folder / "keys/api-keys.json").write_text("{")
        self.assert_code(self.ask("GET", "/v1"), 503, "unavailable")

    def test_slow_searches_end(self):
        with patch("api.operations.READ_SECONDS", -1.0):
            with self.library.open("family") as collection:
                collection.add(Harvest(tuple(record(i, "river " * 400) for i in range(9, 400)),
                                       (), LATE))
            self.assert_code(self.search("river"), 503, "unavailable")

    def test_collections_are_opened_for_reading_only(self):
        with self.library.open("family", read_seconds=5) as collection:
            with self.assertRaises(sqlite3.OperationalError):
                collection.delete(1)
        empty = self.folder / "library/blank.sqlite3"
        empty.touch()
        self.keys.add("blank", ["blank"])
        with self.assertRaises(Exception):
            self.library.open("blank", read_seconds=5)
        self.assertEqual(empty.stat().st_size, 0)


class KeyTests(ApiCase):
    def test_only_hashes_are_kept(self):
        path = self.folder / "keys/api-keys.json"
        self.assertRegex(self.key, r"^gcs_[\w-]{43}$")
        self.assertNotIn(self.key[4:], path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual([item.name for item in path.parent.iterdir()], ["api-keys.json"])
        self.assertNotEqual(self.key, self.keys.add("second", ["family"]))

    def test_refusals(self):
        for name in ("notes", "Notes", "", "a b", "-a"):
            with self.assertRaises(KeysError):
                self.keys.add(name, ["family"])
        with self.assertRaises(KeysError):
            self.keys.remove("absent")

    def test_damaged_files_grant_nothing(self):
        path = self.folder / "keys/api-keys.json"
        good = json.loads(path.read_text())
        entry = good["keys"]["notes"]
        for content in ([], {}, {**good, "schema": "x"}, {**good, "keys": []},
                        {**good, "keys": {"notes": {}}},
                        {**good, "keys": {"notes": {**entry, "sha256": ""}}},
                        {**good, "keys": {"notes": {**entry, "collections": "family"}}},
                        {**good, "keys": {"notes": {**entry, "collections": [1]}}}):
            path.write_text(json.dumps(content))
            with self.subTest(content=str(content)[:60]), self.assertRaises(KeysError):
                self.keys.recognize(self.key)


class ServerCase(ApiCase):
    def setUp(self):
        super().setUp()
        with socket.create_server(("127.0.0.1", 0)) as probe:
            self.port = probe.getsockname()[1]
        self.api = Api(self.library, self.keys, server.hosts(self.port))
        self.errors = io.StringIO()
        noise = contextlib.redirect_stderr(self.errors)
        noise.__enter__()
        self.addCleanup(noise.__exit__, None, None, None)
        self.server = server.Server(self.api, self.port)
        stopped = threading.Event()
        worker = threading.Thread(target=self.server.serve_until, args=(stopped.is_set,))
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(stopped.set)

    def fetch(self, method, target, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        self.addCleanup(connection.close)
        connection.request(method, target, body, {
            "Authorization": f"Bearer {self.key}", "Content-Type": "application/json", **headers})
        reply = connection.getresponse()
        return reply, reply.read()

    def raw(self, data, wait=5):
        with socket.create_connection(("127.0.0.1", self.port), timeout=wait) as client:
            client.sendall(data)
            received = b""
            with contextlib.suppress(ConnectionError):
                while part := client.recv(65_536):
                    received += part
        return received

    def head(self, *lines, method="POST", target="/v1/collections/family/search"):
        return "\r\n".join((f"{method} {target} HTTP/1.1", f"Host: 127.0.0.1:{self.port}",
                            f"Authorization: Bearer {self.key}", *lines, "", "")).encode()


class ServerTests(ServerCase):
    def test_a_real_search(self):
        reply, content = self.fetch("POST", "/v1/collections/family/search",
                                    json.dumps({"query": "script"}))
        self.assertEqual((reply.status, reply.getheader("Content-Type")),
                         (200, "application/json; charset=utf-8"))
        for name, value in {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
                            "Content-Security-Policy":
                                "default-src 'none'; frame-ancestors 'none'",
                            "Server": "GoreeCloudSearch"}.items():
            self.assertEqual(reply.getheader(name).strip(), value)
        self.assertIsNone(reply.getheader("Access-Control-Allow-Origin"))
        for char in b"<>&":
            self.assertNotIn(char, content)
        self.assertIn("<script>", json.loads(content)["results"][0]["title"])
        page = json.loads(self.fetch("GET", "/v1/collections/family/documents/2")[1])
        self.assertIn(MARKUP, page["text"])

    def test_it_listens_on_this_computer_only(self):
        self.assertEqual(self.server.server_address, ("127.0.0.1", self.port))
        listening = Path("/proc/net/tcp").read_text() + Path("/proc/net/tcp6").read_text()
        found = [line.split()[1] for line in listening.splitlines()
                 if line.split()[1].endswith(f":{self.port:04X}") and line.split()[3] == "0A"]
        self.assertEqual(found, [f"0100007F:{self.port:04X}"])

    def test_nothing_is_logged(self):
        self.fetch("POST", "/v1/collections/family/search", json.dumps({"query": "river"}))
        self.raw(b"nonsense\r\n\r\n")
        self.raw(b"GET / HTTP/9.9\r\n\r\n")
        self.assertEqual(self.errors.getvalue(), "")

    def test_malformed_requests_get_the_same_kind_of_answer(self):
        for data in (b"nonsense\r\n\r\n", b"GET /v1 HTTP/9.9\r\n\r\n",
                     b"GET /" + b"a" * 70_000 + b" HTTP/1.1\r\n\r\n",
                     b"GET /v1 HTTP/1.1\r\n" + b"A: b\r\n" * 200 + b"\r\n",
                     self.head(f"Authorization: Bearer {self.key}"), self.head("Host: x"),
                     self.head("Content-Type: application/json"),
                     self.head("Content-Type: application/json", "Content-Length: -1"),
                     self.head("Content-Type: application/json", "Content-Length: 17",
                               "Transfer-Encoding: chunked") + b'{"query":"river"}'):
            with self.subTest(data=data[:30]):
                head, _, content = self.raw(data).partition(b"\r\n\r\n")
                self.assertIn(b" 400 ", head.splitlines()[0])
                self.assertEqual(json.loads(content)["error"]["code"], "invalid_request")

    def test_large_bodies_are_refused_unread(self):
        for length in (16 * 1024 + 1, 10**12):
            started = time.monotonic()
            answer = self.raw(self.head("Content-Type: application/json",
                                        f"Content-Length: {length}"))
            self.assertIn(b" 413 ", answer)
            self.assertLess(time.monotonic() - started, 3)

    def test_other_methods(self):
        for method in ("PUT", "DELETE", "OPTIONS", "PATCH", "TRACE", "X"):
            self.assertEqual(self.fetch(method, "/v1")[0].status, 405)
        reply, content = self.fetch("HEAD", "/v1")
        self.assertEqual((reply.status, content), (405, b""))

    def test_a_defect_reveals_nothing(self):
        with patch.object(Api, "answer", side_effect=RuntimeError("private detail")):
            reply, content = self.fetch("GET", "/v1")
        self.assertEqual(reply.status, 500)
        self.assertNotIn(b"private", content)
        self.assertEqual(self.errors.getvalue(), "A request failed: RuntimeError\n")

    def test_a_slow_request_is_ended(self):
        with patch("serving.http.REQUEST_SECONDS", 0.5):
            started = time.monotonic()
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as client:
                with contextlib.suppress(OSError):
                    for _ in range(100):
                        client.sendall(b"G")
                        time.sleep(0.05)
                        client.setblocking(False)
                        with contextlib.suppress(BlockingIOError):
                            if client.recv(10) == b"":
                                break
                        client.settimeout(10)
            self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(self.fetch("GET", "/v1")[0].status, 200)

    def test_places_are_limited_and_given_back(self):
        held = [socket.create_connection(("127.0.0.1", self.port)) for _ in range(serving.PLACES)]
        time.sleep(0.3)
        answer = self.raw(self.head(method="GET", target="/v1"))
        self.assertIn(b"503 Busy", answer)
        self.assertEqual(json.loads(answer.partition(b"\r\n\r\n")[2])["error"]["code"],
                         "unavailable")
        for client in held:
            client.close()
        time.sleep(0.3)
        for _ in range(3 * serving.PLACES):
            self.assertEqual(self.fetch("GET", "/v1")[0].status, 200)

    def test_finding_out_whether_it_serves(self):
        self.assertTrue(server.is_serving(self.port))
        with socket.create_server(("127.0.0.1", 0)) as silent:
            self.assertFalse(server.is_serving(silent.getsockname()[1]))
        self.assertFalse(server.is_serving(silent.fileno() + 1))


class CommandTests(ApiCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        config = self.folder / ".config/goreecloud/search"
        config.mkdir(parents=True)
        (config / "settings.toml").write_text(f'collections = "{self.folder}/library"\n')
        for change in (patch.dict(os.environ, {"HOME": str(self.folder)}),
                       patch("cli.units.systemctl",
                             new=lambda *words: self.calls.append(words) or ""),
                       patch("cli.api.START_CHECKS", 1)):
            change.start()
            self.addCleanup(change.stop)

    def run_api(self, *arguments):
        shown, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(shown), contextlib.redirect_stderr(errors):
            try:
                status = main(["api", *map(str, arguments)])
            except SystemExit as stop:
                status = stop.code
        self.shown, self.errors = shown.getvalue(), errors.getvalue()
        return status

    def test_keys(self):
        self.assertEqual(self.run_api("key", "add", "app", "--read", "family"), 0)
        key = self.shown.strip()
        keys = KeyFile(self.folder / ".config/goreecloud/search/api-keys.json")
        self.assertEqual(keys.recognize(key).collections, {"family"})
        self.run_api()
        self.assertIn("app  may read family  added", self.shown)
        self.run_api("key", "add", "finder", "--read", "family", "--web")
        self.run_api()
        self.assertIn("finder  may read family and search the web", self.shown)
        self.run_api("key", "remove", "finder")
        self.run_api()
        self.assertNotIn(key, self.shown)
        self.assertEqual(self.run_api("key", "remove", "app"), 0)
        self.assertIsNone(keys.recognize(key))
        self.run_api()
        self.assertIn("There are no keys", self.shown)

    def test_a_key_in_a_file(self):
        target = self.folder / "app.key"
        self.assertEqual(self.run_api("key", "add", "app", "--read", "family", "--read", "empty",
                                      "--output", target), 0)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(target.read_text(), self.shown + self.errors)
        self.assertEqual(self.run_api("key", "add", "b", "--read", "family", "--output", target), 2)
        fresh = self.folder / "b.key"
        self.assertEqual(self.run_api("key", "add", "app", "--read", "family",
                                      "--output", fresh), 2)
        self.assertFalse(fresh.exists())

    def test_unusable_choices(self):
        for arguments in (("key",), ("key", "add", "app"), ("key", "add", "app", "--read", "no"),
                          ("key", "add", "app", "--read", "../x"), ("run", "--port", "80"),
                          ("run", "--port", "x"), ("on", "--host", "0.0.0.0"),
                          ("key", "remove", "x")):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.run_api(*arguments), 2)
        self.assertEqual(self.calls, [])

    def test_the_background_service(self):
        self.assertEqual(self.run_api("on"), 2)
        self.assertIn("Install Search first", self.errors)
        command = self.folder / ".local/bin/gc-search"
        command.parent.mkdir(parents=True)
        command.touch(0o700)
        unit = self.folder / ".config/systemd/user/goreecloud-search-api.service"
        with patch("cli.api.is_serving", return_value=True):
            self.assertEqual(self.run_api("on", "--port", "17999"), 0)
        self.assertIn("api run --port 17999\n", unit.read_text())
        self.assertIn(("restart", "goreecloud-search-api.service"), self.calls)
        with patch("cli.api.is_serving", return_value=False):
            self.assertEqual(self.run_api("on"), 2)
        self.assertIn("did not start", self.errors)
        self.assertEqual(self.run_api("off"), 0)
        self.assertFalse(unit.exists())

    def test_a_request_to_stop_is_never_lost(self):
        looks = []

        def look(service):
            # Python discards whatever is raised while an object is forgotten.
            looks.append(service)
            self.assertLess(len(looks), 3, "it went on serving")
            forgotten = {0}
            reference = weakref.ref(forgotten, lambda _: signal.raise_signal(signal.SIGTERM))
            del forgotten
            self.assertIsNone(reference())
        with socket.create_server(("127.0.0.1", 0)) as probe:
            port = probe.getsockname()[1]
        with patch.object(server.Server, "handle_request", look):
            self.assertEqual(self.run_api("run", "--port", port), 0)
        self.assertEqual(len(looks), 1)

    def test_serving_until_stopped(self):
        with socket.create_server(("127.0.0.1", 0)) as probe:
            port = probe.getsockname()[1]
            busy = subprocess.run([sys.executable, "-m", "cli.main", "api", "run", "--port",
                                   str(port)], cwd=ROOT, capture_output=True, text=True,
                                  timeout=60, check=False)
        self.assertEqual(busy.returncode, 2)
        self.assertNotIn("Traceback", busy.stderr)
        with subprocess.Popen([sys.executable, "-m", "cli.main", "api", "run", "--port", str(port)],
                              cwd=ROOT, stderr=subprocess.PIPE, text=True) as process:
            try:
                self.assertIn(f"http://127.0.0.1:{port}/v1", process.stderr.readline())
                self.assertTrue(server.is_serving(port))
                process.send_signal(signal.SIGTERM)
                self.assertEqual((process.wait(timeout=10), process.stderr.read()), (0, ""))
            finally:
                process.kill()


if __name__ == "__main__":
    unittest.main()
