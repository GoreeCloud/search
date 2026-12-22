# Crawl policy

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.1 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T11:37:30Z |
| Format | UTF-8 Markdown |

The `crawling` package decides whether, where and how fast a job may fetch. It contains no network client: a caller supplies a resolver and a transport. None is included, so this repository cannot fetch a live page.

## Order of checks
Every request, including each redirect hop, passes these steps in order.

| Step | Module | Rule |
| --- | --- | --- |
| 1. URL | `urls.py` | Absolute HTTP(S), public DNS name, no user information, no IP literal in any spelling, no control character or backslash. Ambiguous input is rejected, not repaired. |
| 2. Scope | `job.py` | Named hosts only; subdomains, plain HTTP, ports and a path prefix are explicit choices. HTTPS never redirects to HTTP. |
| 3. Robots | `robots.py` | RFC 9309 through Protego. Rules that cannot be read deny the whole origin. |
| 4. Pace and budgets | `job.py` | One request at a time, at least 0.5 s apart per host, within page, request, byte, depth, frontier and time budgets. |
| 5. Destination | `egress.py` | The name is resolved for this request, every answer must be public, and one address is pinned. |
| 6. Response | `job.py`, `content.py` | The peer must be the pinned address. Size, compression, media type and charset are bounded before parsing. |

## Transport contract
A transport must connect only to `Destination.address`, use `Destination.host` for TLS verification, SNI and the Host header, never follow a redirect, stop reading at `max_bytes`, honor `timeout` for the whole request, and report the address it actually reached. Qualifying a transport against this contract is a prerequisite for any live crawl.

## Deliberately stricter than the standards
- robots.txt answers 401, 403 and 429 deny; RFC 9309 permits treating them as "no rules".
- `noindex` and `nofollow` are honored whichever crawler they name.
- A 429 or 503 ends requests to that host for the rest of the job.
- One non-public DNS answer rejects the complete answer set.

## Operator responsibilities
Pass the public addresses of your own infrastructure to `EgressPolicy(denied_networks=...)`. They are globally routable, so no built-in rule can recognize them. Crawl only sites you are permitted to crawl.

## Known limits
- Internationalized host names must be supplied in their ASCII (`xn--`) form; other spellings are rejected.
- Only gzip or uncompressed bodies in UTF-8, ASCII or windows-1252 are read. A charset declared only inside the HTML is not used.
- A job runs in one process and is not saved. The report lists pending URLs, but there is no resume yet.
- Parsing happens in-process. CPU and memory isolation of a worker is still required before untrusted content is accepted.
