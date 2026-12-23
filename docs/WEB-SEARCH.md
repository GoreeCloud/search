# Web search

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.1 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-23T05:30:00Z |
| Format | UTF-8 Markdown |

No private index can hold the whole web. `gc-search web` therefore asks a web search service that you run or trust, and puts its results and matching pages from your own collections in one list.

```sh
gc-search web solar eclipse 2027
gc-search web --page 2 solar eclipse 2027
```

## Turn it on
It is off until you name a service in `~/.config/goreecloud/search/settings.toml`:
```toml
web_search = "https://searxng.example.org/"
web_language = "en-US"
```
The service must be a [SearXNG](https://github.com/searxng/searxng) server with an HTTPS address and the `json` format enabled. Remove the line to turn web search off again.

## What leaves this computer
- Only `gc-search web` and the API operation `/v1/web/search` send anything. `gc-search search` never does.
- The service receives the words, the language and the page number. It passes the words to search engines such as Google, which see the address of the service instead of yours. Do not search the web for anything you would not want them to read.
- Nothing about your collections is sent: not their names, not their pages, not what matched.
- The words travel in the body of the request, so they do not appear in addresses. Search keeps no history, no log and no cache.

## The list
Both lists are combined by position, with a fixed rule (reciprocal rank fusion): a page that both know about comes higher, and your own page comes first when two are equal. Addresses that differ only in `http` or `https`, `www.` or a final slash count as the same page.

Every result names its sources: `web: google` or `collection: research 12`. When a source of the service does not answer, the list says so. When the service itself does not answer, you still get your own pages.

Titles and excerpts are untrusted plain text. Addresses that the [crawl policy](CRAWL-POLICY.md) would not accept, such as private ones, are left out.

## Known limits
- The results are only as good as the service and the engines it can reach.
- Relevance of the combined list has not been measured.
- Web results are not saved. Crawl a site to keep its pages.
- Images, news and other categories are not supported.
