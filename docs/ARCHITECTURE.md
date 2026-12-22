# Architecture

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.3 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T12:02:07Z |
| Format | UTF-8 Markdown |

Current boundary: local authorized UTF-8 bytes -> original extraction adapter -> selective Trafilatura engine -> plain text and SHA-256 -> JSON CLI. A second boundary decides crawls: seeds and scope -> `crawling` policy -> injected transport -> bounded decoding -> the same extraction adapter -> in-memory report. `transports` implements the transport and resolver interfaces and assembles live crawlers; nothing else may use the network, which a test enforces. See [Crawl policy](CRAWL-POLICY.md). No credentials, no daemon, no storage, and no command that starts a live crawl. Test execution is disposable and read-only with network isolation. Planned: clients -> versioned API -> policy/job orchestration and adapters -> direct retrieval, Trafilatura extraction, Tantivy index, separately authorized SearXNG. Independent index rebuilds from canonical content; ACL and deletion propagation must be implemented before shared collections.
