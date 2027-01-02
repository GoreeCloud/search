# Implemented features

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.24 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2027-01-02T08:58:59+00:00 |
| Format | UTF-8 Markdown |

Each item is verified by automated tests on synthetic data. Nothing here is released. The founder uses development versions.

| Capability | Boundary |
| --- | --- |
| Offline HTML main-text extraction | Trafilatura 2.4.0 selection; UTF-8 bytes up to 512 KiB, plain text up to 128 Ki characters, SHA-256 of the input. |
| Development extraction CLI | Standard input to JSON; no URL input. |
| URL admission and canonicalization | Strict parser, 30,000-case deterministic fuzz test. |
| Destination admission | Public-address tables for IPv4 and IPv6, address pinning, peer verification, operator-denied networks. |
| robots.txt decisions | Protego 0.7.0 with bounded input and fail-closed handling. |
| Bounded crawl job | Scope, redirects, delay, budgets, cancellation, failure isolation, duplicate detection and provenance, exercised over an in-memory site. |
| Direct transport | One pinned address per request over HTTP/1.1 or verified TLS, with one deadline and one size limit for the whole exchange. |
| Live crawler assembly | System name resolution with a time limit; denies attached networks and requires a private operator file. |
| Isolated document worker | One process per page with CPU, memory, time and output limits and no access to files, network or processes; its answers are validated. |
| Crawl command | Named hosts, explicit limits, a private JSON report and safe cancellation. Looks up a shared public address before each crawl and never crawls it. |
| Continued crawls | A new job goes on from a report without repeating finished pages, and tries temporary failures again. |
| Sitemaps | XML, gzip and text files named in robots.txt, read in the sandboxed worker within scope, limits and address rules. |
| Changed pages only | Conditional requests for pages a collection already holds; their links are followed as before. |
| Scheduled updates | Only chosen collections, with an interval and limits each; an optional restricted systemd user timer, off by default; failed and late updates are shown. |
| Document library | Separate private collections with evidence, offline full-text search, permanent deletion, verification, index rebuild and backup. Measured with 100,000 synthetic pages. |
| Web page | Search and saved pages in any browser, light and dark. Works with scripts turned off. Needs a web server in front that checks the sign-in; own list of people and collections. |
| Web page in a container | Docker Compose, without privileges or ports. CI builds the image and checks that the page answers. |
| Sign-in page of its own | Icon, artwork and one button, light and dark. People who are signed in skip it. |
| Animations of its own | The lens gathers stars above the first list of results, and looks around when nothing is found. Without a connection, a broken thread tries to join. Made with styles, plays when the page opens and then rests, holds nothing back, and stands still for people who want less movement. Looked at in Chromium only. |
| Outlines while Search looks | The shape of the results, with the lens of Search going over them, until they come. A quick answer shows none. Without scripts, the browser shows that it waits. Tested in Chromium on Linux with invented data; phones and the live server are not tested. |
| Installable, with an offline page | Opens in a window of its own. Without a connection, a page of Search keeps the words of a search. Tested in Chrome 159 and Firefox 153 on Linux with invented data, including a withdrawal; updates and an incomplete version in Chrome only. Safari, phones and a real installation are not tested. |
| Searches from other apps | `/search?q=WORDS` and a description for browsers. |
| Websites opened often | Added by themselves for people who turn it on; names and days only. Tested with invented websites. Whether a name is sensitive is a judgment by lists and can miss some. |
| Introduction and tips | Shown once to each person on the web page, can be skipped and shown again, without script. Viewed in Chromium at 320, 390 and 1000 pixels, light and dark. |
| Web search | Results of one SearXNG service named by the owner and own pages in one list with sources. Off by default; ordinary searches send nothing. |
| Sparing engines | An engine that refuses is left out for 2 to 24 hours; the list says so, and one engine is always asked. |
| A last resort | One engine that is asked only when all the others gave nothing. |
| Engines that stand in for each other | Take turns by the words of a search; the next one answers in the same search. Tested with invented engines. |
| Search API | Version 1 lists collections, searches and returns pages. Loopback only, a key for every request, permission per collection, strict requests and limits. Every answer is tested against its OpenAPI contract. Off by default. |
| Crawls through the API | Start, follow, list and cancel crawls, with a permission of their own. The listening service only writes to a private queue; a separate process crawls. Tested over an in-memory site: orderly restarts, crashes, cancelling, limits and other keys. Off by default |
| Websites from the page | People with the permission add, follow, read again, stop and remove websites, without script. The page process only writes to the queue. Tested over an in-memory site |
| Guided setup | A few questions in a terminal write the settings and the operator file, only after the last answer. Can be repeated, keeps a copy of earlier settings, can test whether crawls can start, and leads to a first website. |
| Installed command | `gc-search` for one user, from an exact tested revision, with settings, rollback and removal that keeps data. |

Platform: Linux x86_64 with CPython 3.12 or 3.13. Not implemented: native applications, or any platform integration. See [Crawl policy](CRAWL-POLICY.md) for rules and limits.
