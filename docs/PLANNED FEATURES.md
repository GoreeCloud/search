# Planned features

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.1 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T11:37:30Z |
| Format | UTF-8 Markdown |

None of the following is implemented.

| Priority | Capability | Accepted when |
| --- | --- | --- |
| P0 | Scrapy retrieval behind the transport contract | Pinned-address, redirect, timeout and size tests pass against a local server; no forbidden destination is reachable |
| P0 | Isolated extraction worker | CPU, memory and time limits stop a hostile document without ending the job |
| P0 | Normalized document store | Collections are isolated; deletion and restore are tested |
| P0 | Tantivy index and query | The index rebuilds from the store; deleted documents stop matching |
| P0 | Crawl resume, sitemaps and scheduling | An interrupted job continues without repeating requests |
| P1 | Versioned API, saved collections, export | Permission checks and repeatable contract tests |
| P1 | Opt-in SearXNG federation and Search Fusion | No query leaves without consent; every result names its source |
| P1 | Search, Crawl, Library and Console | Accessible, tested workflows |
| P2 | Isolated Playwright rendering, hybrid discovery, monitoring, offline access, CLI/MCP, native clients | Bounded workers; retrieved content is never treated as instructions |

Signature capabilities: Search Fusion, Personal Web Index, Crawl Intelligence, Search Lens, Web Memory, Discovery Graph, Research Mode, Privacy Mode, Web Watch, Offline Search, Source Transparency and Search Workspaces.
