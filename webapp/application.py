"""Decide what a signed-in person gets. Performs no network I/O itself.

A web server in front must let nobody through who has not signed in, remove
the account header that a visitor sends, and set it from the sign-in alone.
Search then still serves only accounts on its own list.
"""
from __future__ import annotations

import re
import secrets
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from crawling.urls import parse_url
from crawls.queue import Queue, QueueError
from federation.answer import WebAnswer
from federation.search import MAX_PAGE, READ_SECONDS, Web, find
from library.query import InvalidQuery
from library.store import Library, LibraryError
from serving.http import Refused, Reply, Request
from serving.limits import Rate
from serving.recent import Recent
from webapp import offline, pages
from webapp.habits import Habits
from webapp.people import People, PeopleError, Person
from webapp.seen import INTRODUCTION, RESULTS, WEBSITES, Seen
from webapp.unsuitable import site_name
from webapp.websites import Refusal, Shown, Websites

ACCOUNT_HEADER = "x-goreecloud-account"
REQUESTS_PER_MINUTE = 300
SEARCHES_PER_MINUTE = 30
# How long going back to results works, and how long the web is not asked again.
RESULTS_SECONDS, RESULTS_KEPT = 3600, 200
ANSWER_SECONDS, ANSWERS_KEPT = 600, 200
# The add-on says so in a header that no other website can send.
# Not X-GoreeCloud-...: the web server takes those away, so that nobody can claim an account.
ADD_ON_HEADER, ADD_ON_NAMES = "x-search-add-on", 50
REFRESH_AFTER = timedelta(days=7)
_STATIC = Path(__file__).with_name("static")
# Launcher and browsers open "/search?q=WORDS". This has to keep working.
_SEARCHES = ("/", "/search")
_OWN_TARGET = re.compile(r"/(?!/|sign-in/)[!-\[\]-~]{0,1199}")  # The gate takes no more.
_FILES = {"/icon.svg": "image/svg+xml",
          "/favicon.ico": "image/x-icon",
          "/apple-touch-icon.png": "image/png",
          "/icon-192.png": "image/png",
          "/icon-512.png": "image/png",
          "/icon-maskable.png": "image/png",
          "/manifest.webmanifest": "application/manifest+json; charset=utf-8",
          "/opensearch.xml": "application/opensearchdescription+xml; charset=utf-8",
          "/tokens.css": "text/css; charset=utf-8",
          "/search.css": "text/css; charset=utf-8",
          "/app.js": "text/javascript; charset=utf-8"}
_WORKER = "/worker.js"
_WEBSITE = re.compile(r"/websites/([1-9][0-9]{0,17})")
_ACTION = re.compile(r"/websites/(add|read|stop|remove)")
_RESULTS = re.compile(r"/results/([A-Za-z0-9_-]{22})")
_OPEN = re.compile(r"/open/([A-Za-z0-9_-]{22})/([1-9][0-9]{0,2})")
_AUTOMATIC = re.compile(r"/automatic/(on|off|clear|allow|visited)")
_INTRODUCTION = re.compile(r"/introduction(?:/([1-9]))?")
_INTRODUCTION_ACTION = re.compile(r"/introduction/(done|again|tip)")
_DOCUMENT = re.compile(r"/pages/([a-z0-9-]{1,63})/([1-9][0-9]{0,17})")


class _Remembering:
    """The web search service, asked once for what one person asks repeatedly."""

    def __init__(self, web: Web, person: Person, answers: Recent[WebAnswer]) -> None:
        self.service = web.service
        self._web = web
        self._person = person
        self._answers = answers

    def ask(self, query: str, page: int) -> WebAnswer:
        key = (self._person.name, query, page)
        if (answer := self._answers.get(key)) is None:
            answer = self._web.ask(query, page)
            if answer.hits and not answer.silent:  # Otherwise it is worth another try.
                self._answers.put(key, answer)
        return answer


class WebPage:
    """An application for ``serving.http``."""

    def __init__(self, library: Library, people: People, address: str, *,
                 web: Web | None = None, sign_in: str | None = None,
                 crawls: Queue | None = None,
                 crawls_are_on: Callable[[], bool] = lambda: True,
                 seen: Seen | None = None, habits: Habits | None = None,
                 offline_is_withdrawn: bool = False,
                 clock: Callable[[], float] = time.monotonic) -> None:
        """``address`` is where people open the page; ``sign_in`` where they sign in.

        Without ``seen`` there is no introduction and there are no tips. Without
        ``habits`` no website is ever added by itself. ``offline_is_withdrawn`` takes what
        devices keep for use without a connection off them again.
        """
        self._origin = _origin(address)
        self._library = library
        self._people = people
        self._web = web
        self._crawls = crawls
        self._crawls_are_on = crawls_are_on
        self._seen = seen
        self._habits = habits if crawls is not None else None
        self._worker = offline.withdrawn() if offline_is_withdrawn else offline.worker()
        self._requests = Rate(REQUESTS_PER_MINUTE, clock)
        self._searches = Rate(SEARCHES_PER_MINUTE, clock)
        self._results: Recent[tuple[Person, Callable[..., bytes], tuple[str, ...]]] = Recent(
            RESULTS_SECONDS, RESULTS_KEPT, clock)
        self._answers: Recent[WebAnswer] = Recent(ANSWER_SECONDS, ANSWERS_KEPT, clock)
        # A search sent after the sign-in has expired is answered by a detour there.
        targets = " ".join(filter(None, ("'self'", sign_in and _origin(sign_in))))
        self._headers = {
            "Content-Security-Policy":
                "default-src 'none'; style-src 'self'; img-src 'self'; manifest-src 'self'; "
                f"script-src {self._origin}/app.js; worker-src {self._origin}{_WORKER}; "
                f"base-uri 'none'; frame-ancestors 'none'; form-action {targets}",
            "Cache-Control": "no-store", "Cross-Origin-Opener-Policy": "same-origin",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
            "Referrer-Policy": "same-origin", "X-Content-Type-Options": "nosniff",
            "X-Robots-Tag": "noindex, nofollow",
        }

    def reply(self, request: Request) -> Reply:
        if request.headers.get("host", "").lower() != self._origin.partition("://")[2]:
            raise Refused(421, "wrong_host", "This page has another address.")
        file = pages.FILES.get(request.target, request.target)
        if request.method == "GET":  # These also come before signing in.
            if file in _FILES:
                return self._file(file)
            if file == _WORKER:
                return self._for_offline(self._worker, "text/javascript; charset=utf-8")
            if file == offline.PAGE_ADDRESS:
                # Plain text: only the worker makes a page of it.
                return self._for_offline(offline.PAGE, "text/plain; charset=utf-8")
        person = self._recognize(request)
        if isinstance(person, Reply):
            return person
        if seconds := self._requests.wait(person.name):
            return self._wait(person, seconds)
        path, _, query = request.target.partition("?")
        try:
            return self._page(request, person, path, query)
        except InvalidQuery as error:
            return self._problem(400, "That cannot be searched", str(error), person)
        except Refusal as refusal:
            return self._problem(refusal.status, "This did not work", refusal.message, person)
        except (LibraryError, QueueError, sqlite3.Error, OSError):
            return self._problem(503, "This cannot be read now", "Try again in a moment.", person)

    def tidy(self) -> None:
        """Forget in time. The server calls this several times a second."""
        self._results.expire()
        self._answers.expire()

    def refuse(self, problem: Refused) -> Reply:
        return self._problem(problem.status, "This did not work", problem.message)

    def _recognize(self, request: Request) -> Person | Reply:
        account = request.headers.get(ACCOUNT_HEADER, "")
        if not account and request.method == "GET":
            back = request.target if _OWN_TARGET.fullmatch(request.target) else "/"
            path, _, query = back.partition("?")
            return self._html(pages.sign_in(
                f"{pages.SIGN_IN}?{urlencode({'to': back})}",
                searching=bool(query) and path in _SEARCHES), 401)
        if not account:
            return self._problem(401, "Please sign in", "Nobody is signed in.")
        try:
            person = self._people.recognize(account)
        except PeopleError:
            return self._problem(503, "Search is not ready", "Its list of people cannot be read.")
        return person or self._problem(
            403, "This account may not use Search", "Ask the owner of this server for access.")

    def _file(self, path: str) -> Reply:
        content = (_STATIC / path[1:]).read_bytes()
        if path == "/opensearch.xml":
            content = content.replace(b"$address", self._origin.encode())
        return Reply(200, content, {**self._headers, "Content-Type": _FILES[path],
                                    "Cache-Control": "private, max-age=3600"})

    def _for_offline(self, content: bytes, kind: str) -> Reply:
        headers = {**self._headers, "Content-Type": kind, "Cache-Control": "no-cache"}
        if kind.startswith("text/javascript"):  # The worker itself may only ask this server.
            headers["Content-Security-Policy"] = (
                "default-src 'none'; connect-src 'self'; frame-ancestors 'none'")
        return Reply(200, content, headers)

    def _page(self, request: Request, person: Person, path: str, query: str) -> Reply:
        action = _ACTION.fullmatch(path) if person.websites and self._crawls else None
        guide = _INTRODUCTION_ACTION.fullmatch(path) if self._seen else None
        automatic = _AUTOMATIC.fullmatch(path) if self._may_learn(person) else None
        if request.method == "POST" and (path == "/" or action or guide or automatic):
            by_add_on = automatic and automatic[1] == "visited"
            if not (request.headers.get(ADD_ON_HEADER) == "add-on" if by_add_on
                    else self._sent_from_here(request)):
                return self._problem(403, "This request came from another website",
                                     "Open Search and try again.", person)
            if request.headers.get("content-type", "").partition(";")[0].strip().lower() \
                    != "application/x-www-form-urlencoded":
                return self._problem(415, "That cannot be used", "Use the form.", person)
            form = request.body().decode("utf-8", "replace")
            if guide:
                return self._guide(person, guide[1], form)
            if automatic:
                return self._set_automatic(person, automatic[1], form)
            if action:
                return self._act(person, action[1], form)
            reply = self._search(person, form)
            if self._is_new(person, INTRODUCTION):  # Its last step is a search.
                self._seen.add(person.account, INTRODUCTION)
            return reply
        if request.method != "GET":
            reply = self._problem(405, "This is not possible here", "Use the links.", person)
            return Reply(reply.status, reply.content, {**reply.headers, "Allow": "GET"})
        if path in _SEARCHES and query:
            return self._search(person, query)
        if path == "/search":
            return self._go_to("/")
        if path == "/":
            if self._is_new(person, INTRODUCTION):
                return self._go_to("/introduction")
            return self._html(pages.start(person, self._service(person)))
        if self._seen and (match := _INTRODUCTION.fullmatch(path)) and not query:
            step = pages.introduction(person, self._service(person), int(match[1] or 1))
            if step is not None:
                return self._html(step)
        if (match := _RESULTS.fullmatch(path)) and not query:
            # Whoever may do something else now does not get to see it either.
            if (kept := self._results.get(match[1])) and kept[0] == person:
                counts = self._may_learn(person) and self._habits.counts_results(person.account)
                return self._html(kept[1](
                    tip_at=path if self._is_new(person, RESULTS) else None,
                    opened_at=f"/open/{match[1]}" if counts else None))
            return self._problem(404, "These results are gone",
                                 "Search keeps them for an hour at most. Search again.", person)
        if self._may_learn(person) and not query:
            if match := _OPEN.fullmatch(path):
                return self._open(person, match[1], int(match[2]))
            if path == "/automatic":
                return self._html(pages.automatic(person, self._habits.of(person.account)))
        if path == "/help" and not query:
            return self._html(pages.explain(person, self._service(person),
                                            guided=self._seen is not None))
        if person.websites and self._crawls and not query:
            websites = self._websites(person)
            if path == "/websites":
                return self._html(pages.websites(person, websites.all(), websites.can_read,
                                                 tip=self._is_new(person, WEBSITES),
                                                 habit=self._habits.of(person.account)
                                                 if self._may_learn(person) else None))
            if match := _WEBSITE.fullmatch(path):
                shown = websites.find(match[1])
                return self._html(pages.website(person, shown, websites.saved(shown.website)))
        if (match := _DOCUMENT.fullmatch(path)) and not query:
            name, number = match[1], int(match[2])
            if name in person.readable and self._library.exists(name):
                with self._library.open(name, read_seconds=READ_SECONDS) as collection:
                    record = collection.get(number)
                if record is not None:
                    return self._html(pages.document(person, name, record))
        return self._problem(404, "There is no such page", "It may have been deleted.", person)

    def _may_learn(self, person: Person) -> bool:
        return self._habits is not None and person.websites is not None

    @staticmethod
    def _name_of(shown: Shown) -> str | None:
        """Return the name of a website that is kept as a whole."""
        name, _, folder = shown.website.choice.name.partition("/")
        return name if not folder else None

    def _open(self, person: Person, results: str, number: int) -> Reply:
        """Lead to a result, and note that its website was opened."""
        kept = self._results.get(results)
        if kept is None or kept[0] != person or number > len(kept[2]):
            return self._problem(404, "These results are gone",
                                 "Search keeps them for an hour at most. Search again.", person)
        address = kept[2][number - 1]
        self._learn(person, [urlsplit(address).hostname or ""])
        return self._go_to(address)

    def _set_automatic(self, person: Person, action: str, form: str) -> Reply:
        fields = self._fields(form) if form else {}
        expected = {"visited": {"names"}, "allow": {"name"}}.get(action, set())
        if fields.keys() != expected:
            raise Refusal(400, "Use the form.")
        if action == "visited":
            names = fields["names"].split()
            if len(names) > ADD_ON_NAMES:
                raise Refusal(400, "These are too many at once.")
            if not self._habits.of(person.account).on:
                return self._problem(409, "This is turned off", "Turn it on in Search.", person)
            self._habits.add_on_reported(person.account)
            self._learn(person, names, often=True)
            return Reply(204, b"", {**self._headers, "Content-Type": "text/plain"})
        if action == "allow":
            self._habits.allow_again(person.account, fields["name"])
        elif action == "clear":
            self._habits.clear(person.account)
        else:
            self._habits.turn(person.account, action == "on")
        return self._go_to("/automatic")

    def _learn(self, person: Person, hosts: list[str], *, often: bool = False) -> None:
        """Count websites that were opened, and add those that are opened often.

        Nothing that goes wrong here may keep a person from where they are going.
        """
        if not self._habits.of(person.account).on:
            return
        own = self._origin.partition("://")[2]
        names = list(dict.fromkeys(filter(None, (site_name(host, own) for host in hosts))))
        try:
            websites, shown = self._websites(person), None
            for name in names:
                if not often:
                    self._habits.note(person.account, name)
                known = name in self._habits.of(person.account).added
                if not (known or self._habits.is_wanted(person.account, name, often=often)):
                    continue
                if not websites.can_read:
                    return
                if shown is None:
                    shown = {self._name_of(each): each for each in websites.all()}
                    self._tidy_up(person, websites, shown)
                if known and name not in shown:
                    self._habits.unmark_added(person.account, name)
                elif name in shown:
                    if known:
                        self._refresh(websites, shown[name])
                    else:  # The person added it before.
                        self._habits.mark_refused(person.account, name)
                elif self._habits.mark_added(person.account, name):
                    self._add(person, websites, name)
        except (Refusal, LibraryError, QueueError, sqlite3.Error, OSError):
            pass  # There is another chance when the website is opened again.

    def _add(self, person: Person, websites: Websites, name: str) -> None:
        try:
            websites.add(name)
        except (Refusal, LibraryError, QueueError, sqlite3.Error, OSError):
            # Too many crawls may be waiting, for example. Leave no empty entry behind.
            self._habits.unmark_added(person.account, name)
            for each in websites.all():
                if self._name_of(each) == name and each.crawl is None:
                    websites.remove(str(each.website.id))
            raise

    def _tidy_up(self, person: Person, websites: Websites,
                 shown: dict[str | None, Shown]) -> None:
        """Take away what was added by itself but gave no page."""
        for name in self._habits.of(person.account).added:
            each = shown.get(name)
            if each is None or each.crawl is None or each.is_busy or each.website.pages:
                continue
            websites.remove(str(each.website.id))
            self._habits.mark_refused(person.account, name)
            del shown[name]

    @staticmethod
    def _refresh(websites: Websites, shown: Shown) -> None:
        read_at = shown.website.read_at
        if read_at and datetime.now(UTC) - datetime.fromisoformat(read_at) > REFRESH_AFTER:
            websites.read(str(shown.website.id))

    def _is_new(self, person: Person, name: str) -> bool:
        return self._seen is not None and not self._seen.has(person.account, name)

    def _guide(self, person: Person, action: str, form: str) -> Reply:
        """Note that the introduction or a tip was seen, or forget it."""
        fields = self._fields(form) if form else {}
        if action != "tip" and fields:
            raise Refusal(400, "Use the form.")
        if action == "again":
            self._seen.forget(person.account)
            return self._go_to("/introduction")
        if action == "done":
            self._seen.add(person.account, INTRODUCTION)
            return self._go_to("/")
        name, back = fields.get("name"), fields.get("back", "")
        if len(fields) != 2 or not (name == RESULTS and _RESULTS.fullmatch(back)
                                    or name == WEBSITES and back == "/websites"):
            raise Refusal(400, "Use the form.")
        self._seen.add(person.account, name)
        return self._go_to(back)

    def _websites(self, person: Person) -> Websites:
        return Websites(self._library, self._crawls, self._crawls_are_on, person.websites)

    def _act(self, person: Person, action: str, form: str) -> Reply:
        """Change the websites of a person, and show the list again."""
        websites, fields = self._websites(person), self._fields(form)
        name = "address" if action == "add" else "id"
        if fields.keys() - ({"id", "sure"} if action == "remove" else {name}) \
                or name not in fields:
            raise Refusal(400, "Use the form.")
        if action == "add":
            try:
                websites.add(fields[name])
            except Refusal as refusal:
                return self._html(pages.websites(person, websites.all(), websites.can_read,
                                                 fields[name], refusal.message), refusal.status)
        elif action == "remove" and fields.get("sure") != "yes":
            shown = websites.find(fields[name])
            stays_out = (self._may_learn(person) and self._habits.of(person.account).on
                         and self._name_of(shown) is not None)
            return self._html(pages.removal(person, shown, stays_out=stays_out))
        else:
            name = self._name_of(websites.find(fields[name])) if action == "remove" else None
            {"read": websites.read, "stop": websites.stop,
             "remove": websites.remove}[action](fields["id"])
            if name is not None and self._may_learn(person):
                self._habits.mark_unwanted(person.account, name)
            self._results.clear()  # They may show what has just been removed.
        return self._go_to("/websites")

    @staticmethod
    def _fields(form: str) -> dict[str, str]:
        """Return the fields of a form, each at most once."""
        try:
            fields = parse_qsl(form, keep_blank_values=True, strict_parsing=True,
                               max_num_fields=5, errors="replace")
        except ValueError:
            raise Refusal(400, "Use the form.") from None
        if len(dict(fields)) != len(fields):
            raise Refusal(400, "Use the form.")
        return dict(fields)

    def _sent_from_here(self, request: Request) -> bool:
        site = request.headers.get("sec-fetch-site")
        if site is not None:
            return site == "same-origin"
        return request.headers.get("origin") == self._origin

    def _service(self, person: Person) -> str | None:
        return self._web.service if self._web is not None and person.web else None

    def _search(self, person: Person, form: str) -> Reply:
        asked = self._fields(form)
        page = asked.get("page", "1")
        if asked.keys() - {"q", "where", "page"} \
                or asked.get("where", pages.EVERYTHING) not in (pages.EVERYTHING, pages.OWN) \
                or page not in map(str, range(1, MAX_PAGE + 1)):
            raise InvalidQuery("Use the form to search.")
        query, where = asked.get("q", ""), asked.get("where", pages.EVERYTHING)
        if seconds := self._searches.wait(person.name):
            return self._wait(person, seconds)
        web = (_Remembering(self._web, person, self._answers)
               if self._web and person.web and where == pages.EVERYTHING else None)
        findings = find(self._library, person.readable, query, int(page), web=web)
        # Going back to results must not search again, and the address of a page
        # stays in the history of the browser, so it does not hold the words.
        name = secrets.token_urlsafe(16)
        self._results.put(name, (person, partial(
            pages.results, person, self._service(person), query, where, int(page), findings),
            tuple(found.url for found in findings.results)))
        return self._go_to(f"/results/{name}")

    def _go_to(self, path: str) -> Reply:
        """Answer a form, so that loading the next page again does not repeat it."""
        return Reply(303, b"", {**self._headers, "Content-Type": "text/plain", "Location": path})

    def _html(self, content: bytes, status: int = 200) -> Reply:
        return Reply(status, content,
                     {**self._headers, "Content-Type": "text/html; charset=utf-8"})

    def _problem(self, status: int, heading: str, message: str,
                 person: Person | None = None) -> Reply:
        return self._html(pages.problem(heading, message, person), status)

    def _wait(self, person: Person, seconds: int) -> Reply:
        reply = self._problem(429, "Too many searches", f"Wait {seconds} seconds.", person)
        return Reply(reply.status, reply.content,
                     {**reply.headers, "Retry-After": str(seconds)})


def _origin(address: str) -> str:
    url = parse_url(address)
    if url.scheme != "https" or url.target != "/":
        raise ValueError("a page address looks like https://search.example.org/")
    return url.origin
