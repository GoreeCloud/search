"""Web search with invented services. No test here leaves this computer."""
import contextlib
import gzip
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

import test_transport
from cli.main import main
from cli.settings import Settings, SettingsError, settings_from
from cli.web import web_search
from crawling.job import TransportError
from federation.answer import (MAX_RESULTS, ProviderError, WebAnswer, WebHit, explain_silent,
                               read_answer)
from federation.merge import Source, combine
from library.records import Harvest
from library.store import Hit, Library
from test_api import MARKUP, ApiCase
from test_library import LATE, record
from transports.provider import WebSearch

JSON = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"


def entry(url="https://example.com/1", title="Title", **fields):
    return {"url": url, "title": title, "content": "Words", "engines": ["alpha"], **fields}


def body(*entries, silent=()):
    return json.dumps({"results": list(entries), "unresponsive_engines": list(silent)}).encode()


def web(*urls, engine="alpha"):
    return [WebHit(url, "Web title", "Web words", None, (engine,)) for url in urls]


def own(*urls):
    return [Hit(number, url, "Own title", "Own words", LATE) for number, url in enumerate(urls, 1)]


class AnswerTests(unittest.TestCase):
    def test_an_ordinary_answer(self):
        answer = read_answer(body(
            entry(title=" A\n<b>title</b> ", content="Some\twords", publishedDate="2026-12-01",
                  engines=["alpha", "beta", "alpha"]),
            entry("https://EXAMPLE.com/a/../2#part"), silent=[["gamma", "timeout"], ["", "x"]]))
        self.assertEqual(answer.hits[0], WebHit("https://example.com/1", "A <b>title</b>",
                                                "Some words", "2026-12-01", ("alpha", "beta")))
        self.assertEqual((answer.hits[1].url, answer.silent),
                         ("https://example.com/2", ("gamma",)))

    def test_why_an_engine_did_not_answer(self):
        for said, shown in (("too many requests", "asked too often"),
                            ("Suspended: too many requests", "asked too often, paused for now"),
                            ("CAPTCHA", "wants proof of a person"),
                            ("access denied", "refuses this server"), ("timeout", "too slow"),
                            ("HTTP error", ""), ("<b>\x1b[31m", ""), ("", ""), (None, ""),
                            (["timeout"], ""), (7, ""), ("Suspended: other", "")):
            with self.subTest(said=said):
                answer = read_answer(body(entry(), silent=[["alpha", said]]))
                self.assertEqual((answer.silent, answer.reasons), (("alpha",), (shown,)))
        answer = read_answer(body(entry(), silent=[
            "bare", ["alpha", "timeout"], ["", "timeout"], ["beta"], ["alpha", "CAPTCHA"], [], 3]))
        self.assertEqual(answer.silent, ("bare", "alpha", "beta"))
        self.assertEqual(answer.reasons, ("", "too slow", ""))
        self.assertEqual(explain_silent(answer.silent, answer.reasons),
                         ["bare", "alpha (too slow)", "beta"])
        self.assertEqual(explain_silent(("alpha",), ()), ["alpha"])
        self.assertEqual(explain_silent(("alpha",), ("too slow", "extra")), ["alpha (too slow)"])

    def test_unusable_addresses_are_left_out(self):
        answer = read_answer(body(*(entry(url) for url in (
            "javascript:alert(1)", "file:///etc/passwd", "https://10.0.0.1/", "https://localhost/",
            "https://user:pass@example.com/", "https://router.lan/", "", None, 1, ["x"],
            "https://example.com/\x1b[31m", "https://example.com/" + "a" * 3_000)),
            "text", None, [], entry("https://example.com/good")))
        self.assertEqual([hit.url for hit in answer.hits], ["https://example.com/good"])

    def test_texts_become_bounded_printable_lines(self):
        hit = read_answer(body(entry(title="a\x1b[31m\u202eb\ud800" + "x" * 900,
                                     content="c\r\n\x00d " * 900, engines=["e\x07" * 99, 1, ""],
                                     publishedDate="soon\x1b"))).hits[0]
        for text in (hit.title, hit.excerpt, *hit.engines):
            self.assertTrue(text.isprintable())
            text.encode("utf-8")
        self.assertLessEqual((len(hit.title), len(hit.excerpt), len(hit.engines[0])),
                             (300, 500, 60))
        self.assertTrue(hit.excerpt.endswith("\u2026"))
        self.assertEqual((len(hit.engines), hit.published_at), (1, None))
        empty = read_answer(body({"url": "https://example.com/", "title": 1, "content": {},
                                  "engines": "alpha"})).hits[0]
        self.assertEqual((empty.title, empty.excerpt, empty.engines), ("", "", ()))

    def test_repeats_and_floods_are_bounded(self):
        many = body(*(entry(f"https://example.com/{i}") for i in range(MAX_RESULTS + 50)),
                    silent=[[f"engine {i}", ""] for i in range(500)])
        answer = read_answer(many)
        self.assertEqual((len(answer.hits), len(answer.silent)), (MAX_RESULTS, 50))
        self.assertEqual(len(read_answer(body(entry(), entry())).hits), 1)

    def test_anything_else_is_refused(self):
        for content in (b"", b"<html>", b"[]", b"{}", b'"x"', b"\xff", b"[" * 100_000,
                        b'{"results": {}}', b'{"results": [], "unresponsive_engines": 1}'):
            with self.subTest(content=content[:20]), self.assertRaises(ProviderError) as caught:
                read_answer(content)
            self.assertEqual(caught.exception.reason, "unexpected_answer")


class CombiningTests(unittest.TestCase):
    def urls(self, *arguments):
        return [page.url.removeprefix("https://example.com") for page in combine(*arguments)]

    def test_positions_decide_and_own_pages_come_first_among_equals(self):
        site = "https://example.com"
        self.assertEqual(self.urls([("notes", own(f"{site}/a", f"{site}/b"))],
                                   web(f"{site}/x", f"{site}/y")), ["/a", "/x", "/b", "/y"])
        self.assertEqual(self.urls([("notes", own(f"{site}/a", f"{site}/both"))],
                                   web(f"{site}/x", f"{site}/both")), ["/both", "/a", "/x"])
        self.assertEqual(self.urls([], []), [])

    def test_the_same_page_is_shown_once_with_every_source(self):
        found = combine([("notes", own("https://www.example.com/a/")),
                         ("other", own("https://example.com/a"))],
                        [WebHit("http://example.com/a", "Web", "Web", "2026-12-01", ("x", "y"))])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].sources, [
            Source("collection", "notes", 1), Source("collection", "other", 1),
            Source("web", "x"), Source("web", "y")])
        self.assertEqual((found[0].title, found[0].url, found[0].published_at),
                         ("Own title", "https://www.example.com/a/", "2026-12-01"))
        different = combine([], web("https://example.com/a", "https://example.com/a?b=1",
                                    "https://example.com/A", "https://wwwexample.com/a"))
        self.assertEqual(len(different), 4)

    def test_every_web_result_names_a_source(self):
        found = combine([], [WebHit("https://example.com/", "", "", None, ())])
        self.assertEqual(found[0].sources, [Source("web", "unknown")])


class ProviderTests(unittest.TestCase):
    setUpClass = classmethod(test_transport.TlsTests.setUpClass.__func__)

    def ask(self, *parts, query="caf\u00e9 & tea", page=1, context=None, path="/",
            engines=None, only=None, resolver=lambda host: ["127.0.0.1"]):
        def reply(server, channel):
            head, _, form = server.read_request(channel).partition(b"\r\n\r\n")
            length = int(re.search(rb"Content-Length: (\d+)", head)[1])
            while len(form) < length and (part := channel.recv(65_536)):
                form += part
            server.received[-1] = head + b"\r\n\r\n" + form
            for part in parts:
                channel.sendall(part)
        with test_transport.Server(reply, context or self.valid) as server:
            self.server = server
            service = WebSearch(f"https://example.com:{server.port}{path}", "en-US",
                                engines=engines, transport=self.transport,
                                resolver=resolver)
            return service.ask(query, page, engines=only)

    def test_the_request_holds_the_words_in_its_body_only(self):
        content = body(entry())
        answer = self.ask(JSON + b"\r\n" + content, page=3, path="/searx/")
        self.assertEqual(len(answer.hits), 1)
        head, _, form = self.server.received[0].partition(b"\r\n\r\n")
        lines = head.decode().split("\r\n")
        self.assertEqual(lines[0], "POST /searx/search HTTP/1.1")
        self.assertNotIn(b"caf", head)
        self.assertEqual({line.partition(":")[0].lower() for line in lines[1:]},
                         {"host", "user-agent", "accept", "accept-encoding", "content-type",
                          "content-length", "connection"})
        self.assertIn(f"Content-Length: {len(form)}", lines)
        self.assertEqual(parse_qs(form.decode()), {
            "q": ["caf\u00e9 & tea"], "format": ["json"], "categories": ["general"],
            "language": ["en-US"], "pageno": ["3"]})

    def test_named_engines_replace_the_choice_of_the_service(self):
        self.ask(JSON + b"\r\n" + body(entry()), engines="google cse, yahoo")
        form = self.server.received[0].partition(b"\r\n\r\n")[2]
        self.assertEqual(parse_qs(form.decode()), {
            "q": ["caf\u00e9 & tea"], "format": ["json"], "engines": ["google cse,yahoo"],
            "language": ["en-US"], "pageno": ["1"]})

    def test_some_engines_for_one_time(self):
        self.ask(JSON + b"\r\n" + body(entry()), engines="google cse, yahoo", only=["yahoo"])
        form = self.server.received[0].partition(b"\r\n\r\n")[2]
        self.assertEqual(parse_qs(form.decode())["engines"], ["yahoo"])

    def test_the_engines_come_from_the_settings(self):
        for engines in ("google cse, yahoo", None):
            service = web_search(Settings(web_search="https://example.com/", web_engines=engines))
            if engines:
                self.assertEqual(service._groups, [["google cse"], ["yahoo"]])
                service = service._web
            self.assertEqual(service._fields.get("engines"),
                             "google cse,yahoo" if engines else None)

    def test_engines_that_stand_in_for_each_other(self):
        service = web_search(Settings(web_search="https://example.com/",
                                      web_engines="google cse|google, bing| yahoo"))
        self.assertEqual(service._groups, [["google cse", "google"], ["bing", "yahoo"]])
        self.assertEqual(service._web._fields["engines"], "google cse,google,bing,yahoo")
        self.assertEqual(settings_from({"web_engines": "a|b|c|d|e,f"}).web_engines, "a|b|c|d|e,f")
        self.assertIsNone(service._last_resort)
        service = web_search(Settings(web_search="https://example.com/", web_engines="yahoo",
                                      web_last_resort="mwmbl"))
        self.assertEqual((service._groups, service._last_resort), ([["yahoo"]], "mwmbl"))
        for values in ({"web_last_resort": "mwmbl"}, {"web_engines": "a", "web_last_resort": "a,b"},
                       {"web_engines": "a", "web_last_resort": "a|b"},
                       {"web_engines": "a", "web_last_resort": "A"}):
            with self.subTest(values=values), self.assertRaises(SettingsError):
                settings_from(values)

    def test_compressed_answers(self):
        answer = self.ask(JSON + b"Content-Encoding: gzip\r\n\r\n" + gzip.compress(body(entry())))
        self.assertEqual(len(answer.hits), 1)

    def test_failures_have_a_reason(self):
        for reason, parts in {
            "status_429": [b"HTTP/1.1 429 No\r\n\r\n"], "unexpected_answer": [JSON + b"\r\n{}"],
            "status_302": [b"HTTP/1.1 302 Go\r\nLocation: https://other.com/\r\n\r\n"],
            "protocol_error": [b"nonsense\r\n\r\n"],
            "body_too_large": [JSON + b"Content-Length: 99999999\r\n\r\n"],
            "unsupported_encoding": [JSON + b"Content-Encoding: br\r\n\r\nx"],
        }.items():
            with self.subTest(reason=reason), self.assertRaises(ProviderError) as caught:
                self.ask(*parts)
            self.assertEqual(caught.exception.reason, reason)
        for resolver in (lambda host: [], lambda host: (_ for _ in ()).throw(OSError())):
            with self.assertRaises(ProviderError) as caught:
                self.ask(resolver=resolver)
            self.assertEqual(caught.exception.reason, "resolution_failed")

    def test_the_words_are_not_sent_to_an_unproven_service(self):
        for context in (self.other, self.expired):
            with self.assertRaises(ProviderError) as caught:
                self.ask(JSON + b"\r\n{}", context=context)
            self.assertEqual(caught.exception.reason, "tls_failed")
            self.assertEqual([data for data in self.server.received if data], [])

    def test_a_fixed_address_replaces_dns_but_not_the_certificate(self):
        with patch("transports.provider.SystemResolver", side_effect=AssertionError):
            service = WebSearch("https://example.com/", "en", address="127.0.0.1")
            self.assertEqual(service._resolver("example.com"), ["127.0.0.1"])
        for address in ("localhost", "", "127.0.0.1:80"):
            with self.assertRaises(ValueError):
                WebSearch("https://example.com/", "en", address=address)
        with test_transport.Server(test_transport.replying(JSON + b"\r\n{}"),
                                   self.other) as server:
            service = WebSearch(f"https://example.com:{server.port}/", "en", address="127.0.0.1",
                                transport=self.transport)
            with self.assertRaises(ProviderError) as caught:
                service.ask("river")
        self.assertEqual(caught.exception.reason, "tls_failed")

    def test_only_encrypted_addresses_are_accepted(self):
        for address in ("http://example.com/", "https://10.0.0.1/", "https://example.com/?q=",
                        "example.com", "https://localhost/", "https://u:p@example.com/"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                WebSearch(address, "en")


class FakeService:
    service = "searxng.example.com"

    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def ask(self, query, page=1, *, engines=None):
        self.asked.append((query, page))
        self.engines = engines
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        home = patch.dict(os.environ, {"HOME": str(self.folder)})
        home.start()
        self.addCleanup(home.stop)
        self.settings('web_search = "https://searxng.example.com/"')
        self.library = Library(self.folder / ".local/share/goreecloud/search")
        with self.library.open("notes", create=True) as collection:
            collection.add(Harvest((record(1, "The river notes.", "Own page"),), (), LATE))
        self.service = FakeService(WebAnswer(tuple(web("https://example.com/web",
                                                       "https://example.com/1")), ("gamma",),
                                             ("too slow",)))

    def settings(self, text):
        path = self.folder / ".config/goreecloud/search/settings.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_search(self, *arguments, typed=None):
        shown, errors = io.StringIO(), io.StringIO()
        with (patch("cli.web.WebSearch", return_value=self.service) as made,
              patch("builtins.input", return_value=typed),
              contextlib.redirect_stdout(shown), contextlib.redirect_stderr(errors)):
            try:
                status = main([str(argument) for argument in arguments])
            except SystemExit as stop:
                status = stop.code
        self.made, self.shown, self.errors = made, shown.getvalue(), errors.getvalue()
        return status

    def test_one_list_with_sources(self):
        self.assertEqual(self.run_search("web", "river", "bank"), 0)
        self.assertEqual(self.service.asked, [("river bank", 1)])
        self.assertEqual(self.run_search("web", "river"), 0)
        self.assertLess(self.shown.index("Own page"), self.shown.index("Web title"))
        self.assertIn("[collection: notes 1, web: alpha]", self.shown)
        self.assertIn("2 found, 2 shown. Asked searxng.example.com.", self.shown)
        self.assertIn("Did not answer: gamma (too slow).", self.errors)
        self.assertEqual(self.made.call_args.args, ("https://searxng.example.com/", "en"))
        self.assertEqual(self.made.call_args.kwargs, {"engines": None, "address": None})

    def test_a_refusing_engine_is_left_out_the_next_time(self):
        self.settings('web_search = "https://searxng.example.com/"\nweb_engines = "gamma, beta"')
        self.service.answer = WebAnswer(tuple(web("https://example.com/1")), ("gamma",),
                                        ("asked too often",))
        self.assertEqual(self.run_search("web", "river"), 0)
        self.assertEqual(self.service.engines, ["gamma", "beta"])
        self.assertIn("Did not answer: gamma (asked too often).", self.errors)
        self.service.answer = WebAnswer(tuple(web("https://example.com/1")))
        self.assertEqual(self.run_search("web", "river"), 0)
        self.assertEqual(self.service.engines, ["beta"])
        self.assertIn("Did not answer: gamma (left out for now after a refusal).", self.errors)
        kept = self.folder / ".local/state/goreecloud/search/engine-pauses.json"
        self.assertNotIn("river", kept.read_text())
        kept.unlink()
        self.run_search("web", "river")
        self.assertEqual(self.service.engines, ["gamma", "beta"])

    def test_words_can_stay_out_of_the_shell_history(self):
        self.run_search("web", "--page", 2, typed="quiet words")
        self.assertEqual(self.service.asked, [("quiet words", 2)])

    def test_own_pages_when_the_web_fails(self):
        self.service.answer = ProviderError("timeout")
        self.assertEqual(self.run_search("web", "river"), 0)
        self.assertIn("The web could not be searched: timeout.", self.errors)
        self.assertIn("Own page", self.shown)
        self.assertNotIn("Asked", self.shown)
        self.assertEqual(self.run_search("web", "absent"), 1)

    def test_the_web_when_own_pages_cannot_be_searched(self):
        (self.folder / ".local/share/goreecloud/search/broken.sqlite3").write_bytes(b"x" * 999)
        self.assertEqual(self.run_search("web", "river"), 0)
        self.assertIn("broken cannot be searched now.", self.errors)
        blank = self.folder / ".local/share/goreecloud/search/blank.sqlite3"
        blank.touch()
        self.run_search("web", "river")
        self.assertEqual(blank.stat().st_size, 0)  # Searching only reads.
        self.assertEqual(self.run_search("web", "--", "-river"), 0)
        self.assertIn("2 found", self.shown)

    def test_nothing_is_sent_while_it_is_off(self):
        self.settings("")
        self.assertEqual(self.run_search("web", "river"), 2)
        self.assertIn("Web search is off.", self.errors)
        self.made.assert_not_called()

    def test_ordinary_searches_never_send_anything(self):
        with (patch("transports.provider.WebSearch.ask", side_effect=AssertionError),
              patch("socket.socket", side_effect=AssertionError)):
            for arguments in (("search", "notes", "river"), ("list",), ("show", "notes", 1)):
                self.assertEqual(self.run_search(*arguments), 0)
        self.assertEqual(self.service.asked, [])

    def test_unusable_input(self):
        for arguments in (("web", " "), ("web", "a" * 513), ("web", "--page", 0, "a"),
                          ("web", "--page", 11, "a"), ("web", "--limit", 0, "a")):
            self.assertEqual(self.run_search(*arguments), 2)
        self.assertEqual(self.service.asked, [])
        for text in ('web_search = "http://example.com/"', 'web_search = "x"', "web_search = 1",
                     'web_search = "https://example.com/"\nweb_language = "english"',
                     'web_search = "https://example.com/"\nweb_language = "en&x=1"',
                     *(f'web_search = "https://example.com/"\nweb_engines = "{names}"' for names in
                       ("a,,b", ",a", "a,", "a|", "|a", "a||b", "a|b|c|d|e|f", "a|B", "Yahoo", "a&b", "a" * 41, "a,b,c,d,e,f,g,h,i,j,k"))):
            self.settings(text)
            with (self.subTest(text=text), contextlib.redirect_stderr(io.StringIO()) as errors,
                  patch("transports.provider.WebSearch.ask", side_effect=AssertionError)):
                self.assertEqual(main(["web", "river"]), 2)
            self.assertNotIn("Traceback", errors.getvalue())

    def test_untrusted_text_cannot_control_the_terminal(self):
        with self.library.open("notes") as collection:
            collection.add(Harvest((record(2, "river \x1b[31m red"),), (), LATE))
        self.run_search("web", "river")
        self.assertNotIn("\x1b", self.shown)

    def test_json(self):
        self.assertEqual(self.run_search("web", "--json", "river"), 0)
        found = json.loads(self.shown)
        self.assertEqual((found["service"], found["failure"], len(found["results"])),
                         ("searxng.example.com", None, 2))


class ApiTests(ApiCase):
    def setUp(self):
        super().setUp()
        self.service = FakeService(WebAnswer((
            WebHit("https://example.com/w", MARKUP[:60], "Words", "2026-12-01", ("alpha",)),
            *web("https://example.com/1")), ()))
        self.api._web = self.service
        self.web_key = self.keys.add("web", ["family", "gone"], web=True)

    def find(self, query="river", *, key=None, **fields):
        return self.ask("POST", "/v1/web/search", {"query": query, **fields},
                        key=key or self.web_key)

    def test_one_list(self):
        found = self.find().body
        self.assertEqual(self.service.asked, [("river", 1)])
        self.assertEqual(found["web"], {"service": "searxng.example.com", "state": "complete",
                                        "silent": []})
        self.assertEqual((found["next_page"], len(found["results"])), (2, 4))
        both = next(page for page in found["results"] if page["url"] == "https://example.com/1")
        self.assertEqual([source["kind"] for source in both["sources"]], ["collection", "web"])
        self.assertEqual(self.ask("GET", "/v1/collections/family/documents/"
                                  f"{both['sources'][0]['document']}").body["url"], both["url"])

    def test_the_web_needs_its_own_permission(self):
        self.assert_code(self.find(key=self.key), 403, "web_not_permitted")
        self.api._web = None
        self.assert_code(self.find(), 403, "web_not_permitted")
        self.assertEqual(self.service.asked, [])

    def test_other_collections_are_never_included(self):
        self.assertEqual(self.find("secret").body["results"][0]["sources"][0]["kind"], "web")
        self.assertNotIn("private", json.dumps(self.find("secret river").body))

    def test_only_this_operation_asks_the_web(self):
        self.ask("POST", "/v1/collections/family/search", {"query": "river"}, key=self.web_key)
        self.ask("GET", "/v1/collections", key=self.web_key)
        self.assertEqual(self.service.asked, [])

    def test_own_pages_when_the_web_fails(self):
        for reason in ("timeout", "status_429"):
            self.service.answer = ProviderError(reason)
            found = self.find().body
            self.assertEqual((found["web"]["state"], found["next_page"], len(found["results"])),
                             ("unavailable", None, 3))
            self.assertNotIn(reason, json.dumps(found))
        self.service.answer = WebAnswer((), ("alpha",))
        self.assertEqual(self.find().body["web"], {"service": "searxng.example.com",
                                                   "state": "partial", "silent": ["alpha"]})

    def test_requests_are_strict(self):
        for fields in ({"page": 0}, {"page": 11}, {"page": "1"}, {"limit": 5}):
            self.assert_code(self.find(**fields), 400, "invalid_request")
        for query in ("", " ", "a" * 513):
            self.assert_code(self.find(query), 400, "invalid_query")
        self.assertEqual(self.service.asked, [])
        self.assertEqual(self.find("-river").status, 200)
        self.assertIsNone(self.find(page=10).body["next_page"])

    def test_the_web_has_a_lower_rate(self):
        for _ in range(30):
            self.assertEqual(self.find().status, 200)
        self.assert_code(self.find(), 429, "too_many_requests")
        self.assertEqual(len(self.service.asked), 30)
        self.assertEqual(self.ask("GET", "/v1", key=self.web_key).status, 200)

    def test_older_keys_may_not_search_the_web(self):
        path = self.folder / "keys/api-keys.json"
        content = json.loads(path.read_text())
        del content["keys"]["web"]["web"]
        path.write_text(json.dumps(content))
        self.assert_code(self.find(), 403, "web_not_permitted")
        content["keys"]["web"]["web"] = "yes"
        path.write_text(json.dumps(content))
        self.assert_code(self.find(), 503, "unavailable")


class ErrorTests(unittest.TestCase):
    def test_transport_reasons_are_kept(self):
        class Broken:
            def post(self, *arguments):
                raise TransportError("timeout")
        with self.assertRaises(ProviderError) as caught:
            WebSearch("https://example.com/", "en", transport=Broken(),
                      resolver=lambda host: ["127.0.0.1"]).ask("river")
        self.assertEqual(caught.exception.reason, "timeout")


if __name__ == "__main__":
    unittest.main()
