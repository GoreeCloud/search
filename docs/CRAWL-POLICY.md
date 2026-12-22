# Crawl policy

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.2 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T12:02:07Z |
| Format | UTF-8 Markdown |

The `crawling` package decides whether, where and how fast a job may fetch. It contains no network client: a caller supplies a resolver and a transport. The `transports` package provides both, and is the only first-party code that may use the network.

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
A transport must connect only to `Destination.address`, use `Destination.host` for TLS verification, SNI and the Host header, never follow a redirect, stop reading at `max_bytes`, honor `timeout` for the whole request, and report the address it actually reached.

`transports/direct.py` implements this contract with the Python standard library and is tested against real loopback sockets and TLS. Tests cover redirects, name and issuer mismatches, expired certificates, stalled handshakes, slow and endless replies, damaged framing and random input. Certificate verification cannot be turned off, and proxy settings are ignored.

## Live crawls
`transports.live.live_crawler` is the only supported way to build a crawler with network access. It denies three sets of addresses:

1. Every non-public address.
2. Every network the host itself is attached to, read at start. This matters because a server's own address, and home devices on IPv6, are often globally routable.
3. Every network in the operator file, which is required. Without it no live crawler can be built.

The operator file is private and stays outside this repository. It holds one address or network per line; `#` starts a comment:

```text
# Placeholder values. List every public address you own.
203.0.113.7
2001:db8:12::/48
```

There is no command for live crawls yet. Extraction still runs inside the crawler process, so only fetch sites you trust until it is isolated.

## Deliberately stricter than the standards
- robots.txt answers 401, 403 and 429 deny; RFC 9309 permits treating them as "no rules".
- `noindex` and `nofollow` are honored whichever crawler they name.
- A 429 or 503 ends requests to that host for the rest of the job.
- One non-public DNS answer rejects the complete answer set.

## Operator responsibilities
Keep the operator file complete when your public addresses change. A home connection with a changing address needs its current one listed. Crawl only sites you are permitted to crawl.

## Known limits
- Internationalized host names must be supplied in their ASCII (`xn--`) form; other spellings are rejected.
- Only gzip or uncompressed bodies in UTF-8, ASCII or windows-1252 are read. A charset declared only inside the HTML is not used.
- Finding the networks of the host needs Linux and `/usr/bin/ip`.
- Only HTTP/1.1 is used, and each request opens a new connection.
- A job runs in one process and is not saved. The report lists pending URLs, but there is no resume yet.
- Parsing happens in-process. CPU and memory isolation of a worker is still required before untrusted content is accepted.
