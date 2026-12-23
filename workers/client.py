"""Read documents in a disposable sandboxed process, one per document.

A hostile document may take over the process that parses it. It then holds no
files, no network and no other document, and its answer is still checked here
as untrusted input.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
from hashlib import sha256
from threading import Timer

from adapters.extraction import MAX_OUTPUT_CHARS, Extraction
from crawling.content import ContentRejected, clean_title
from crawling.reading import Document
from crawling.sitemap import Sitemap
from crawling.urls import CrawlUrl, parse_url

MAX_RESULT_BYTES = 8 * 1024 * 1024
_REASON = re.compile(r"[a-z_]{1,40}")
_CHECK = (b"<article><h1>Check</h1><p>This synthetic paragraph has enough ordinary "
          b"words for the extractor to keep it as the main text.</p></article>")


def _reasons(values: list[str]) -> tuple[str, ...]:
    if not all(_REASON.fullmatch(value) for value in values):
        raise ValueError("unexpected reason")
    return tuple(values)


def _document(output: bytes, html: bytes, max_links: int) -> Document:
    """Validate a result; raise ``ValueError`` or ``TypeError`` if it is wrong."""
    result = json.loads(output)
    if "reason" in result:
        raise ContentRejected(*_reasons([result["reason"]]))
    index, links, rejected, failure, text, title = (
        result[name] for name in ("index", "links", "rejected", "failure", "text", "title"))
    if (type(index) is not bool or type(links) is not list
            or type(rejected) is not list
            or len(links) > max_links or len(rejected) > max_links + 1):
        raise ValueError("unexpected shape")
    urls = _addresses(links)
    if type(title) is not str or clean_title(title) != title:
        raise ValueError("unexpected title")
    if text is None:
        return Document(index, urls, _reasons(rejected), failure=_reasons([failure])[0],
                        title=title)
    if (type(text) is not str or not text or len(text) > MAX_OUTPUT_CHARS
            or not index or failure):
        raise ValueError("unexpected text")
    text.encode("utf-8")
    return Document(index, urls, _reasons(rejected),
                    Extraction(text, sha256(html).hexdigest()), title=title)


def _addresses(values: list[str]) -> tuple[CrawlUrl, ...]:
    urls = tuple(parse_url(value) for value in values)
    if [url.url for url in urls] != values:
        raise ValueError("an address is not canonical")
    return urls


def _sitemap(output: bytes, max_urls: int) -> Sitemap:
    """Validate a result; raise ``ValueError`` or ``TypeError`` if it is wrong."""
    result = json.loads(output)
    if "reason" in result:
        raise ContentRejected(*_reasons([result["reason"]]))
    pages, nested, rejected = (result[name] for name in ("pages", "nested", "rejected"))
    if (type(pages) is not list or type(nested) is not list or type(rejected) is not dict
            or len(pages) + len(nested) > max_urls or len(rejected) > 40
            or any(type(count) is not int or not 0 < count <= max_urls
                   for count in rejected.values())):
        raise ValueError("unexpected shape")
    _reasons(list(rejected))
    return Sitemap(_addresses(pages), _addresses(nested), rejected)


class IsolatedReader:
    """A ``DocumentReader`` and ``SitemapReader`` that survives any input."""

    def __init__(self, *, cpu_seconds: int = 10, wall_seconds: float = 20.0,
                 memory_bytes: int = 768 * 1024 * 1024,
                 module: str = "workers.extract") -> None:
        self._command = (sys.executable, "-P", "-B", "-m", module,
                         str(cpu_seconds), str(memory_bytes))
        self._wall_seconds = wall_seconds
        self._environment = {
            "LC_ALL": "C.UTF-8",
            "PYTHONPATH": os.pathsep.join(os.path.abspath(entry) for entry in sys.path)}

    def __call__(self, html: bytes, base: CrawlUrl, robots_header: str,
                 max_links: int) -> Document:
        header = {"kind": "document", "base": base.url, "robots": robots_header,
                  "max_links": max_links}
        output = self._run(json.dumps(header).encode() + b"\n" + html)
        try:
            return _document(output, html, max_links)
        except ContentRejected:
            raise
        except (ValueError, TypeError, KeyError, RecursionError):
            raise ContentRejected("reader_invalid") from None

    def sitemap(self, body: bytes, base: CrawlUrl, max_urls: int) -> Sitemap:
        header = {"kind": "sitemap", "base": base.url, "max_urls": max_urls}
        output = self._run(json.dumps(header).encode() + b"\n" + body)
        try:
            return _sitemap(output, max_urls)
        except ContentRejected:
            raise
        except (ValueError, TypeError, KeyError, RecursionError):
            raise ContentRejected("reader_invalid") from None

    def verify(self) -> None:
        """Confirm that this host can run the sandbox, or raise."""
        try:
            document = self(_CHECK, parse_url("https://example.com/"), "", 1)
        except ContentRejected as error:
            raise RuntimeError(f"the document sandbox failed: {error.reason}") from None
        if document.extraction is None:
            raise RuntimeError("the document sandbox returned no text")

    def _run(self, request: bytes) -> bytes:
        expired: list[bool] = []
        with subprocess.Popen(
                self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, cwd="/", env=self._environment,
                start_new_session=True) as process:
            def expire() -> None:
                expired.append(True)
                process.kill()
            timer = Timer(self._wall_seconds, expire)
            timer.daemon = True
            timer.start()
            try:
                try:
                    process.stdin.write(request)
                    process.stdin.close()
                except BrokenPipeError:
                    pass  # it ended early; its exit status says why
                output = process.stdout.read(MAX_RESULT_BYTES + 1)
                if len(output) > MAX_RESULT_BYTES:
                    process.kill()
                status = process.wait()
            finally:
                timer.cancel()
                process.kill()
        if expired or status == -signal.SIGXCPU:
            raise ContentRejected("reader_timeout")
        if status:
            raise ContentRejected("reader_crashed")
        return output
