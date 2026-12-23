# Crawl policy

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.9 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-23T16:32:00Z |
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

## Going on, sitemaps and changed pages
**Resuming.** `gc-search crawl --resume REPORT` starts with the pages the earlier crawl did not visit. Finished pages are not requested again. Pages that failed for a reason that may pass, such as a timeout or a server error, are tried once more. The scope and depth come from the report unless you name start pages; the other limits start afresh. Every address is admitted again, and robots.txt is read again. Save the new report with `--output` if you may want to go on from there.

**Sitemaps.** When no linked page is left to visit, the crawler reads the sitemaps that robots.txt names, in XML, gzip or plain text, and the sitemaps they name in turn. The files pass the same scope, robots, address and pace checks as pages, except the path prefix. Their pages count as linked from a start page and stay subject to every rule. A file may hold 4 MiB, and at most 20,000 of its entries are used. `--max-sitemaps` sets how many are read; 0 or a depth of 0 turns them off. `lastmod` and priorities are ignored.

**Changed pages only.** A collection remembers the `ETag` and `Last-Modified` values of its pages. The next crawl into it sends one of them, and a site that supports this answers "not modified" without sending the page. The crawler then follows the links it kept. `noindex` and `nofollow` in the header of that answer still count. Only the standard forms of both values are kept or sent. A site could use an `ETag` to recognize a returning crawler; the crawler already names itself in every request. `--refetch` sends nothing back and reads every page in full.

## Scheduled updates
```sh
gc-search schedule add research https://www.example.org/ --every 1d --max-pages 100
gc-search schedule
gc-search update
gc-search schedule on
```
A schedule entry is a crawl into one collection with an interval from 1 hour to 90 days. Nothing else is ever updated. Adding an entry shows its scope and limits and makes no request; adding the same collection again replaces it.

- **One run per interval.** A run that reaches its limits goes on where it stopped at the next interval. A finished one starts again and asks only for changes. Give large sites more pages or a shorter interval.
- **Off by default.** `schedule on` writes a systemd user timer that looks for due updates every hour. `schedule off` removes it. `gc-search update` runs what is due now, and `gc-search update COLLECTION` one collection at once.
- **Failures are visible.** `gc-search schedule` names each failure with its reason and ends with status 1. `list` and `search` point to it. So does an update that is late, for example because the timer is off. A failed update is tried again after 6 hours, or sooner if its interval is shorter.
- **Private.** The schedule is kept in `~/.config/goreecloud/search/schedule.json`. Results and unfinished progress are in `~/.local/state/goreecloud/search`. They hold addresses and content hashes, never page text. Addresses of deleted pages can stay there until the crawl is finished.

The timer runs while you are signed in, or always when lingering is on for your account. Only one update runs at a time.

## Live crawls
`transports.live.live_crawler` is the only supported way to build a crawler with network access. It denies three sets of addresses:

1. Every non-public address.
2. Every network the host itself is attached to, read at start. This matters because a server's own address, and home devices on IPv6, are often globally routable.
3. Every network in the operator file, which is required. Without it no live crawler can be built.

The operator file is private and stays outside this repository. `gc-search setup` makes it. It holds one address or network per line; `#` starts a comment. An owner without public addresses says so in the setup, which then writes a reserved example network, because an empty file could also be a mistake:

```text
# Placeholder values. List every public address you own.
203.0.113.7
2001:db8:12::/48
```

A host without a public IPv4 address shares one with its local network, and a home provider can change it. Such a host must name an address lookup: a page that returns the caller's address, alone or as an `ip=` line. The crawler asks it before every crawl and adds the answer to the denied addresses for that crawl. It does not start when the lookup fails.

`gc-search crawl` (`python -m cli.crawl` from a clone) is the command for live crawls. It shows the scope and limits before the first request, then adds the pages to a collection, writes a report that only its owner can read, or both. It never overwrites a report. The first Ctrl+C or termination signal stops after the current page and keeps what was read; the second ends without a result. Exit status: 0 when at least one page was read or confirmed unchanged, 1 when none was, unless a continued crawl had none left, 2 when nothing was started, 130 when stopped.

## Reading documents
A live crawler never parses a page or sitemap itself. `workers.client.IsolatedReader` starts one process for each, and that process:

1. limits its own CPU time (10 s), memory (768 MiB), file writes and core dumps;
2. loads the parser and runs it once on a built-in sample;
3. installs a kernel system call filter that leaves memory management, its open standard streams and exit;
4. only then reads the page.

After step 3 it cannot open files, use the network, start processes or send signals. The crawler ends it after 20 s, limits the size of its answer and checks every field, so a page that takes over its worker can only return wrong text and links for itself. Links still pass the full admission sequence.

A page that exceeds a limit is recorded as `reader_timeout`, `reader_crashed` or `reader_invalid`, and the job continues. Building a live crawler fails on a host that cannot run the sandbox. The filter is written for Linux on x86_64.

## Deliberately stricter than the standards
- robots.txt answers 401, 403 and 429 deny; RFC 9309 permits treating them as "no rules".
- `noindex` and `nofollow` are honored whichever crawler they name.
- A 429 or 503 ends requests to that host for the rest of the job.
- One non-public DNS answer rejects the complete answer set.

## Operator responsibilities
Keep the operator file complete when the public addresses of your servers change. The shared IPv4 address of a home connection is handled automatically and does not belong in it. Crawl only sites you are permitted to crawl.

## Known limits
- Internationalized host names must be supplied in their ASCII (`xn--`) form; other spellings are rejected.
- Only gzip or uncompressed bodies in UTF-8, ASCII or windows-1252 are read. A charset declared only inside the HTML is not used.
- Finding the networks of the host needs Linux and `/usr/bin/ip`.
- Only HTTP/1.1 is used, and each request opens a new connection.
- A job runs in one process and is saved when it ends. If the process is killed or the power fails, the pages read by that job are lost.
- Whether a page changed is what its site says. `--refetch` does not depend on that.
- robots.txt and compressed bodies are handled in the crawler process, within size and work limits.
- Starting a process for each page takes roughly a second, and a job cannot be cancelled while a page is being read.
