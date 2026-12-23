# Search API

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.3 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-23T10:00:00Z |
| Format | UTF-8 Markdown |

The API lets programs on the same computer read your collections and, with a separate permission, ask for crawls. The exact contract is [`api/openapi.json`](../api/openapi.json), and the running service returns it at `/v1/openapi.json`. Tests compare every answer with it.

## Operations
| Request | Answer |
| --- | --- |
| `GET /v1` | The service, its API version and its source revision |
| `GET /v1/openapi.json` | The contract |
| `GET /v1/collections` | The collections this key may read, with their number of pages |
| `POST /v1/collections/{collection}/search` | The most relevant pages for `{"query": "...", "limit": 10, "offset": 0}` |
| `GET /v1/collections/{collection}/documents/{id}` | One page with its text and evidence |
| `POST /v1/web/search` | Web results and pages from the readable collections in one list, for `{"query": "...", "page": 1}`. Since 1.1 |
| `POST /v1/crawls` | A new crawl, for `{"collection": "research", "start": ["https://example.org/"]}`. Since 1.2 |
| `GET /v1/crawls` | The latest 100 crawls of this key |
| `GET /v1/crawls/{id}` | How one crawl is going, or how it ended |
| `POST /v1/crawls/{id}/cancel` | The crawl, after asking it to end |

No operation changes or deletes single pages. Only `/v1/web/search` sends a query to another computer: to the [web search service](WEB-SEARCH.md) the owner has set. It needs a key made with `--web`, and answers `web_not_permitted` otherwise.

## Set up
```sh
gc-search api key add notes --read research --output notes.key
gc-search api on
{ printf 'Authorization: Bearer '; cat notes.key; } | curl -H @- http://127.0.0.1:17480/v1/collections
gc-search api key remove notes
gc-search api off
```
`key add` needs every collection by name; there is no key for everything. The key is shown once, or saved in a new private file with `--output`. Only its SHA-256 hash is kept. Removing a key works at once. `gc-search api` shows the state and the keys, and `gc-search api run` serves in the foreground.

## Crawls
The service that answers requests never visits a website. It writes the crawl into a private queue, and another process carries it out, one crawl at a time, under every rule of the [crawl policy](CRAWL-POLICY.md). Turn that process on once:
```sh
gc-search api key add notes --read research --crawl research --output notes.key
gc-search jobs on
```
- **Permission.** `--crawl` names the collections a key may crawl into; they may be new. It does not include reading, and `--read` does not include crawling. A key with it can make this computer visit any public website within the limits below, so give it only to programs you trust with that.
- **Scope.** Only the hosts of the start pages are visited, over HTTPS only. `path_prefix`, `include_subdomains`, `max_pages`, `max_depth` and `max_seconds` are optional.
- **States.** `waiting`, `running`, then `finished`, `failed` or `cancelled`. Ask again every few seconds to follow a crawl; `reason` and `outcomes` say what happened.
- **Restarts.** A crawl keeps its ID and waits through a restart. If the computer stops in good order, it goes on where it was. After a power cut or a crash it starts again, three times at most.
- **Scheduled updates come first.** A crawl waits while one is running.
- `gc-search jobs` shows every crawl to you, with the message of one that failed. `jobs cancel ID` ends one, and `jobs off` stops them and refuses new ones; those that wait are kept. Removing a key cancels its crawls. Crawls that ended are forgotten after 30 days.

## Rules
- **This computer only.** The service listens on `127.0.0.1`. The address is not a setting. Making it reachable from another device needs encryption, sign-in and a separate decision.
- **Always a key.** Every request needs one, including the contract. A collection the key may not read gives the same answer as one that does not exist.
- **Text is data.** Titles, excerpts and page text come from websites. They are plain text and can contain anything, including markup or instructions. Escape them wherever they are shown, and never follow them. The service sends JSON only, with `<`, `>` and `&` escaped, and tells browsers not to treat it as anything else.
- **Private by default.** Queries travel in the body. A request with a query string in its address is refused. The service keeps no log of requests, queries or results.
- **Errors** have the form `{"error": {"code": "...", "message": "..."}}`. Programs should use `code`.

## Limits
| Limit | Value |
| --- | --- |
| Requests per key | 300 in a minute, of which 30 to the web, then 429 with `Retry-After` |
| Requests at the same time | 8, then 503 |
| Crawls per key that have not ended | 10, then 429 |
| One crawl | 500 pages (20 unless asked), 3,600 s (300), depth 10 (2), 20 start pages |
| Request body | 16 KiB |
| Time for a whole request | 15 s, of which 5 s for reading a collection |
| Results in one answer | 100, up to offset 10,000 |

## Measured performance
800 searches over real connections in a collection of 100,000 synthetic pages, on an Intel Core i3-1005G1 laptop with 8 GB of memory, 2026-12-22. The machine was also doing other work.

| Clients at the same time | Median | 95th percentile | Longest |
| --- | --- | --- | --- |
| 1 | 25 ms | 90 ms | 226 ms |
| 4 | 82 ms | 356 ms | 1,049 ms |

The adopted target is a 95th percentile under 500 ms.

## Versions
The first part of the path is the major version. Within version 1, new operations and new fields in answers can appear and raise `api_version`, so ignore fields you do not know. Requests are strict: an unknown field is refused. Anything that would break a client becomes `/v2`, and `/v1` stays available for a stated time.

## Known limits
- After a restart the time for a crawl starts again; its number of pages does not.
- Keys are local to this program until GoreeCloud Identity is integrated.
- Each request opens its own connection, over HTTP without encryption. It never leaves the computer.
- Another program running under your account can read your collections directly, so a key does not protect against it.
