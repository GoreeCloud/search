#!/usr/bin/env python3
"""Try in a real browser what Search shows while it looks for results. Invented data only.

    PYTHONPATH=engines/trafilatura:.:tests python scripts/check-outlines.py [--browser FILE] [--pictures FOLDER]

Needs the same as scripts/check-offline.py and uses its small web server.
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

_FILE = Path(__file__).with_name("check-offline.py")
_SPEC = importlib.util.spec_from_file_location("check_offline", _FILE)
offline = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(offline)
SEARCH = offline.SEARCH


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
        gateway = offline.Gateway(Path(folder))
        go, answer = threading.Event(), gateway.service.ask
        go.set()

        def slow(*words: object, **more: object) -> object:
            go.wait(20)
            return answer(*words, **more)

        gateway.service.ask = slow
        threading.Thread(target=gateway.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(executable_path=options.browser, args=[
            "--ignore-certificate-errors", "--no-proxy-server",
            f"--host-resolver-rules=MAP * 127.0.0.1:{gateway.server_port}"])
        problems: list[str] = []

        def visit(**kind: object):
            context = browser.new_context(**kind)
            context.add_cookies([{"name": "signed", "value": "in", "url": SEARCH}])
            page = context.new_page()
            page.on("pageerror", lambda error: problems.append(str(error)))
            page.on("console", lambda note: problems.append(note.text)
                    if "Content Security" in note.text or "Refused" in note.text else None)
            page.goto(SEARCH + "/")
            return page

        def picture(page: object, name: str) -> None:
            if options.pictures:
                options.pictures.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=options.pictures / f"{name}.png")

        # A browser takes no questions while it waits for the next page. So what it shows is
        # looked at without sending the form, and then a real search notes down what it showed.
        def pretend(page: object) -> None:
            page.evaluate("""document.querySelector("form.search").dispatchEvent(
                new SubmitEvent("submit", {bubbles: true, cancelable: true}))""")
            page.wait_for_selector(".outlines li >> nth=2", state="attached")

        note = """addEventListener("submit", () => setTimeout(() => sessionStorage.setItem("shown",
            [document.querySelectorAll(".outlines li").length, document.getElementById("q").value]), 500))"""

        for name, kind in {"phone": {"viewport": {"width": 390, "height": 844}},
                           "small": {"viewport": {"width": 320, "height": 568}},
                           "dark": {"viewport": {"width": 390, "height": 844}, "color_scheme": "dark"},
                           "computer": {"viewport": {"width": 1280, "height": 860}}}.items():
            page = visit(**kind)
            page.fill("#q", f"river {name}")
            check(f"{name}: the empty live region is outside the busy content", page.evaluate(
                """[document.getElementById("search-waiting").textContent,
                document.getElementById("search-waiting").closest("#content")]""") == ["", None])
            pretend(page)
            page.wait_for_timeout(700)
            check(f"{name}: three outlines, and a screen reader hears that it searches", page.evaluate(
                """[document.querySelectorAll(".outlines li").length, document.querySelector(".outlines").ariaHidden,
                document.getElementById("search-waiting").textContent, document.getElementById("content").ariaBusy,
                document.getElementById("search-waiting").closest("[aria-busy=true]")]""")
                == [3, "true", "Searching", "true", None])
            check(f"{name}: the words stay", page.input_value("#q") == f"river {name}")
            check(f"{name}: nothing is wider than the screen", page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"))
            picture(page, f"looking-{name}")

            page.goto(SEARCH + "/")
            page.evaluate(note)
            page.fill("#q", f"river {name}")
            go.clear()
            threading.Timer(1.5, go.set).start()
            page.press("#q", "Enter")
            page.wait_for_url("**/results/*")
            check(f"{name}: a slow search shows them, with the words",
                  page.evaluate("sessionStorage.getItem('shown')") == f"3,river {name}")
            check(f"{name}: then the results", "1 result" in page.inner_text("h1")
                  and not page.locator(".outlines").count())
            picture(page, f"found-{name}")
            page.go_back()
            check(f"{name}: going back leads to the page as it was",
                  page.inner_text("h1") == "What are you looking for?"
                  and not page.locator(".outlines").count()
                  and page.locator("#search-waiting").inner_text() == "")
            page.context.close()

        page = visit(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
        pretend(page)
        check("with less movement, all of it is still",
              page.evaluate("document.getAnimations().length") == 0)

        # An answer that is known already comes at once, and then there is nothing to wait for.
        page.goto(SEARCH + "/")
        for turn in range(2):
            page.evaluate("""new MutationObserver(all => all.forEach(one => one.addedNodes.forEach(node =>
                node.className?.includes?.("outlines") && sessionStorage.setItem("seen", "1"))))
                .observe(document.body, {childList: true, subtree: true})""")
            page.fill("#q", "still water")
            page.press("#q", "Enter")
            page.wait_for_url("**/results/*")
            if not turn:
                page.evaluate("sessionStorage.removeItem('seen')")
                page.goto(SEARCH + "/")
        check("a quick answer shows no outlines", page.evaluate("sessionStorage.getItem('seen')") is None)

        # Without scripts, everything works as before.
        page = visit(viewport={"width": 390, "height": 844}, java_script_enabled=False)
        page.fill("#q", "no script")
        page.press("#q", "Enter")
        page.wait_for_url("**/results/*")
        check("without scripts, a search works as before", "1 result" in page.inner_text("h1"))
        check("nothing was refused by the rules of the page", not problems)
        print(*problems, sep="\n")
        browser.close()
    print("All passed." if not failed else f"{len(failed)} failed.")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
