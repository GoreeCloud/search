"""Read one document or sitemap from standard input inside the sandbox.

Run by ``workers.client`` only. Everything trusted is loaded and exercised
first; privileges are dropped before the first byte of the request is read.
"""
from __future__ import annotations

import gzip
import json
import os
import sys

from workers.sandbox import limit_resources, lock_down

MAX_HEADER_BYTES = 256 * 1024

# Loads every module that reading a document may import lazily.
_WARM_UP = """<html><head><meta name="robots" content="all"><base href="/"></head>
<body><article><h1>Warm up</h1><p>This synthetic paragraph has enough ordinary
words for the extractor to keep it, and it is discarded straight away.</p>
<p>A second paragraph makes the same extractor take its usual path.</p>
<a href="/a">a</a><a href="https://\u00e9.com/">b</a><a href="https://[::1/">c</a>
<table><tr><td>cell</td></tr></table><ul><li>item</li></ul></article></body></html>"""

_SITEMAP = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>/a</loc></url>
<url><loc>https://[::1/</loc></url></urlset>"""


def main() -> None:
    limit_resources(int(sys.argv[1]), int(sys.argv[2]))
    from adapters.extraction import MAX_INPUT_BYTES
    from crawling.content import ContentRejected
    from crawling.reading import read_document
    from crawling.sitemap import MAX_SITEMAP_BYTES, MAX_SITEMAP_URLS, read_sitemap
    from crawling.urls import parse_url

    base = parse_url("https://example.com/")
    for document in (_WARM_UP, "<p>x", "<!-- -->"):
        try:
            read_document(document.encode(), base, "all", 5)
        except ContentRejected:
            continue
    for sitemap in (_SITEMAP, gzip.compress(_SITEMAP), b"https://example.com/", b"<x>"):
        try:
            read_sitemap(sitemap, base, 5)
        except ContentRejected:
            continue
    json.dumps(json.loads('{"a": [true, null, 1, "\\u00e9"]}'))
    lock_down()

    header = json.loads(sys.stdin.buffer.readline(MAX_HEADER_BYTES))
    base = parse_url(header["base"])
    try:
        if header["kind"] == "sitemap":
            sitemap = read_sitemap(sys.stdin.buffer.read(MAX_SITEMAP_BYTES), base,
                                   min(header["max_urls"], MAX_SITEMAP_URLS))
            result = {"pages": [url.url for url in sitemap.pages],
                      "nested": [url.url for url in sitemap.nested],
                      "rejected": sitemap.rejected}
        else:
            document = read_document(sys.stdin.buffer.read(MAX_INPUT_BYTES), base,
                                     header["robots"], header["max_links"])
            result = {"index": document.index,
                      "links": [link.url for link in document.links],
                      "rejected": document.rejected, "failure": document.failure,
                      "title": document.title,
                      "text": document.extraction and document.extraction.text}
    except ContentRejected as error:
        result = {"reason": error.reason}
    sys.stdout.write(json.dumps(result))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
