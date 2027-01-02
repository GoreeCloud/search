#!/usr/bin/env python3
"""Try in a real browser what Search does without a connection. Invented data only.

    PYTHONPATH=engines/trafilatura:.:tests python scripts/check-offline.py [--browser FILE] [--pictures FOLDER]

Needs Playwright for Python, Chrome or Chromium, and openssl. It starts Search behind a small
web server of its own on this computer, and no request leaves the computer.
"""
from __future__ import annotations

import argparse
import html
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from crawls.queue import Queue
from federation.answer import WebAnswer
from library.store import Library
from serving.http import Request
from test_web_search import FakeService, web
from webapp import offline
from webapp.application import WebPage
from webapp.people import People

SEARCH, ACCOUNT = "https://search.example.com", "a" * 64
HOSTILE = '"><img src=x onerror=document.title=1><!--if own-->%ADDRESS%$&'


class Gateway(ThreadingHTTPServer):
    """Stands in for the web server and the sign-in in front of Search, and for other websites."""
    daemon_threads = True
    down = False

    def __init__(self, folder: Path) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                        "-subj", "/CN=example.com", "-keyout", folder / "key", "-out",
                        folder / "certificate"], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(folder / "certificate", folder / "key")
        self.socket = context.wrap_socket(self.socket, server_side=True)
        people = People(folder / "people.json")
        people.add("ann", ACCOUNT, ["notes"], web=True, websites="notes")
        library = Library(folder / "library")
        with library.open("notes", create=True):
            pass
        self.service = FakeService(WebAnswer(tuple(web("https://elsewhere.example.net/found"))))
        self.queue = Queue(folder / "queue.db")
        self.seen: list[tuple[str, str, str, str]] = []
        self.options = {"web": self.service, "crawls": self.queue}
        self.library, self.people = library, people
        self.page = self.new_page()

    def new_page(self, **options: object) -> WebPage:
        return WebPage(self.library, self.people, SEARCH + "/", **self.options, **options)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        host = self.headers["Host"]
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if host != "search.example.com":
            return self.send(200, {"Content-Type": "text/html"}, f"""<title>{host}</title>
<form method="post" action="{SEARCH}/websites/add"><input name="address" value="https://bad.example.org/">
<button>go</button></form><a href="{SEARCH}/search?q=linked">link</a>""".encode())
        self.server.seen.append((self.command, self.path, body.decode(),
                                 self.headers.get("Sec-Fetch-Site", "")))
        if self.server.down:
            return self.send(502, {}, b"")
        if self.path.startswith("/sign-in/start"):
            return self.send(302, {"Location": "https://auth.example.com/"}, b"")
        headers = {name.lower(): value for name, value in self.headers.items()
                   if not name.lower().startswith("x-goreecloud-")}
        if "signed=in" in headers.get("cookie", ""):
            headers["x-goreecloud-account"] = ACCOUNT
        reply = self.server.page.reply(Request(self.command, self.path, headers, lambda: body))
        self.send(reply.status, reply.headers, reply.content)

    do_POST = do_GET

    def send(self, status: int, headers: dict, content: bytes) -> None:
        self.send_response(status)
        for name, value in {**headers, "Content-Length": str(len(content))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_: object) -> None:
        pass


def main() -> int:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--browser")
    options.add_argument("--pictures", type=Path)
    options = options.parse_args()
    failed: list[str] = []

    def check(name: str, holds: object) -> None:
        print(f"{'ok  ' if holds else 'FAIL'} {name}", flush=True)
        if not holds:
            failed.append(name)

    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        gateway = Gateway(Path(folder))
        threading.Thread(target=gateway.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(executable_path=options.browser, args=[
            "--ignore-certificate-errors", "--no-proxy-server",
            f"--host-resolver-rules=MAP * 127.0.0.1:{gateway.server_port}"])
        context = browser.new_context(viewport={"width": 390, "height": 844})
        page = context.new_page()
        devices = context.new_cdp_session(page)
        problems: list[str] = []
        page.on("console", lambda note: problems.append(note.text) if "Content Security" in note.text
                or "Refused" in note.text else None)
        page.on("pageerror", lambda error: problems.append(str(error)))

        def ready() -> None:
            page.evaluate("""navigator.serviceWorker.ready.then(() => navigator.serviceWorker.controller
                || new Promise(go => navigator.serviceWorker.addEventListener("controllerchange", go))
                ).then(() => 1)""")

        def heading() -> str:
            return page.inner_text("h1")

        def no_connection(off: bool) -> None:
            waiting = not off and page.locator("#again").count()
            context.set_offline(off)
            if waiting:  # It opens by itself now.
                page.wait_for_selector("#again", state="detached")
                page.wait_for_load_state()

        def looks_right() -> bool:
            return page.evaluate("""document.querySelector("header img").naturalWidth > 0
                && getComputedStyle(document.querySelector("header")).height === "64px"
                && getComputedStyle(document.querySelector("svg.apart .thread")).fill === "none" """)

        def sent() -> tuple[str, str, str, str]:
            return [seen for seen in gateway.seen if seen[0] == "POST"][-1]

        def picture(name: str) -> None:
            if options.pictures:
                options.pictures.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=options.pictures / f"{name}.png")

        # Before signing in.
        page.goto(SEARCH + "/")
        ready()
        check("the sign-in page installs the worker", heading() == "GoreeCloud Search")
        no_connection(True)
        page.goto(SEARCH + "/")
        check("offline before signing in", heading() == "You are offline"
              and "Signed in as" not in page.content())
        no_connection(False)

        context.add_cookies([{"name": "signed", "value": "in", "url": SEARCH}])
        page.goto(SEARCH + "/")
        check("online, pages come from the server", "What are you looking for?" in heading())
        page.fill("#q", "river")
        page.press("#q", "Enter")
        page.wait_for_url("**/results/*")
        check("a search works through the worker", "1 result" in heading())
        check("and counts as sent from here", ("POST", "/", "q=river&where=everything", "same-origin")
              in gateway.seen)
        page.click("ol.results h2 a")
        page.wait_for_url("https://elsewhere.example.net/found")
        check("a result opens its website", page.title() == "elsewhere.example.net")
        page.go_back()
        check("going back shows the results again", "1 result" in heading())

        # A search without a connection.
        page.goto(SEARCH + "/")
        no_connection(True)
        asked = len(gateway.service.asked)
        page.fill("#q", HOSTILE)
        page.press("#q", "Enter")
        page.wait_for_selector("text=Your words are still here")
        picture("offline-search")
        check("offline, a search shows our page", heading() == "You are offline")
        check("with the words, as text", page.input_value("#q") == HOSTILE
              and page.locator("main img").count() == 0)
        check("nothing else of the page is left over",
              "%WORDS%" not in page.content() and "<!--" not in page.content())
        no_connection(False)
        page.wait_for_timeout(300)
        check("it is not sent by itself", len(gateway.service.asked) == asked)
        page.fill("#q", "later")
        page.press("#q", "Enter")
        page.wait_for_url("**/results/*")
        check("searching again works", gateway.service.asked[-1][0] == "later")

        page.goto(SEARCH + "/")
        page.check("input[value=own]", force=True)
        no_connection(True)
        page.fill("#q", "private words")
        page.press("#q", "Enter")
        page.wait_for_selector("text=This looks in your own pages only.")
        no_connection(False)
        asked = len(gateway.service.asked)
        page.press("#q", "Enter")
        page.wait_for_url("**/results/*")
        check("'Only my pages' stays so and sends nothing to the web",
              len(gateway.service.asked) == asked
              and sent()[2:] == ("q=private+words&where=own", "same-origin"))

        no_connection(True)
        devices.send("Network.clearBrowserCache")
        page.goto(SEARCH + "/search?q=from+launcher")
        check("offline, icon and styles come from the device", looks_right())
        check("a search from another app keeps its words", page.input_value("#q") == "from launcher")
        page.goto(SEARCH + "/help")
        check("another page", "opens by itself" in page.inner_text("main"))
        picture("offline-page")
        no_connection(False)
        check("opens by itself when connected again",
              heading() == "Help" and page.url == SEARCH + "/help")

        page.goto(SEARCH + "/websites")
        no_connection(True)
        page.fill("input[name=address]", "https://kept.example.org/")
        page.press("input[name=address]", "Enter")
        page.wait_for_selector("text=may not have been saved")
        check("a change is not claimed to be done", page.locator("#again").count() == 0)
        no_connection(False)
        page.wait_for_timeout(300)
        check("and is not repeated", not any("kept.example" in seen[2] for seen in gateway.seen))

        gateway.down = True
        devices.send("Network.clearBrowserCache")  # Otherwise the browser helps out.
        page.goto(SEARCH + "/help")
        check("when only Search is down", heading() == "Search does not answer")
        check("with its icon and styles", looks_right())
        picture("silent")
        gateway.down = False
        page.wait_for_selector("#again", state="detached")
        check("it opens by itself when Search is back", heading() == "Help")

        # Other websites.
        page.goto("https://bad.example.org/")
        page.click("button")
        page.wait_for_load_state()
        check("a form of another website is still refused",
              "came from another website" in page.inner_text("main")
              and sent()[1:] == ("/websites/add", "address=https%3A%2F%2Fbad.example.org%2F",
                                 "cross-site"))
        page.goto("https://bad.example.org/")
        page.click("a")
        page.wait_for_url("**/results/*")
        check("a link to a search works", "1 result" in heading())

        page.goto(SEARCH + "/sign-in/start?to=/")
        check("signing in leads on to the other server", page.url == "https://auth.example.com/")

        # What is kept.
        page.goto(SEARCH + "/help")
        held = page.evaluate("""async () => { const held = {};
            for (const name of await caches.keys())
              held[name] = (await (await caches.open(name)).keys()).map(each => each.url);
            return [held, localStorage.length, (await indexedDB.databases()).length]; }""")
        check("only our own files are kept", len(held[0]) == 1 and held[1:] == [0, 0]
              and sorted(*held[0].values()) == sorted(SEARCH + address for address in offline.KEPT))

        # A new version, one that is not complete, and taking it back.
        def names() -> list[str]:
            return page.evaluate("caches.keys()")

        def update(expected: list[str]) -> bool:
            page.evaluate("navigator.serviceWorker.getRegistration().then(r => r.update())"
                          ".then(() => 1, () => 0)")
            page.wait_for_timeout(500)  # Enough for a wrong one to do harm.
            for _ in range(40):
                if names() == expected:
                    return True
                page.wait_for_timeout(250)
            return False

        first, good = names(), gateway.page._worker
        gateway.page._worker = good.replace(first[0].encode(), b"search-broken").replace(
            b'"/icon.svg": "sha256-', b'"/icon.svg": "sha256-AAAA')
        check("a version that is not complete changes nothing", update(first))
        no_connection(True)
        page.goto(SEARCH + "/")
        check("and the one before still works", heading() == "You are offline")
        no_connection(False)
        page.goto(SEARCH + "/help")
        gateway.page._worker = good.replace(first[0].encode(), b"search-next")
        check("a new version takes its place", update(["search-next"]))
        gateway.page = gateway.new_page(offline_is_withdrawn=True)
        check("a withdrawn one leaves nothing", update([]))
        page.goto(SEARCH + "/help")
        check("and Search works without it", heading() == "Help")

        plain = browser.new_context(java_script_enabled=False)
        plain.add_cookies([{"name": "signed", "value": "in", "url": SEARCH}])
        page_without = plain.new_page()
        page_without.goto(SEARCH + "/")
        page_without.fill("#q", "river")
        page_without.press("#q", "Enter")
        page_without.wait_for_url("**/results/*")
        check("everything works with scripts turned off", "1 result" in page_without.inner_text("h1"))
        check("no rule of the page was broken", not problems)
        for problem in problems:
            print("   ", html.escape(problem)[:300])
        browser.close()
    print(f"{len(failed)} failed" if failed else "All passed")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
