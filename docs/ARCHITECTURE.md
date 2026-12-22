# Architecture

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.6 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T18:07:58Z |
| Format | UTF-8 Markdown |

Current boundary: local authorized UTF-8 bytes -> original extraction adapter -> selective Trafilatura engine -> plain text and SHA-256 -> JSON CLI. A second boundary decides crawls: seeds and scope -> `crawling` policy -> injected transport -> bounded decoding -> a document reader -> in-memory report. For live crawls the reader is a disposable sandboxed process (`workers`) around the same extraction adapter. `transports` implements the transport and resolver interfaces and assembles live crawlers; nothing else may use the network, which a test enforces. See [Crawl policy](CRAWL-POLICY.md). A third boundary keeps results: crawl report -> validated records -> `library` collections, each one SQLite file with pages and FTS5 index in the same transactions -> offline search. No credentials, no daemon, and one command, `cli.crawl`, that starts a live crawl and saves its report. Test execution is disposable and read-only with network isolation. Planned: clients -> versioned API -> policy/job orchestration and adapters -> direct retrieval, Trafilatura extraction, the SQLite index, separately authorized SearXNG. Independent index rebuilds from canonical content; ACL and deletion propagation must be implemented before shared collections.
