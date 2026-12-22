# Implemented features

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.1 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T11:37:30Z |
| Format | UTF-8 Markdown |

Each item is verified by automated tests on synthetic data. Nothing here is released or deployed.

| Capability | Boundary |
| --- | --- |
| Offline HTML main-text extraction | Trafilatura 2.4.0 selection; UTF-8 bytes up to 512 KiB, plain text up to 128 Ki characters, SHA-256 of the input. |
| Development extraction CLI | Standard input to JSON; no URL input. |
| URL admission and canonicalization | Strict parser, 30,000-case deterministic fuzz test. |
| Destination admission | Public-address tables for IPv4 and IPv6, address pinning, peer verification, operator-denied networks. |
| robots.txt decisions | Protego 0.7.0 with bounded input and fail-closed handling. |
| Bounded crawl job | Scope, redirects, delay, budgets, cancellation, failure isolation, duplicate detection and provenance, exercised over an in-memory site. |

Platform: Linux x86_64 with CPython 3.12 only. Not implemented: a live transport, storage, index, query, API, user interface, or any platform integration. See [Crawl policy](CRAWL-POLICY.md) for rules and limits.
