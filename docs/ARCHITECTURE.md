# Architecture

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.2 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T11:37:30Z |
| Format | UTF-8 Markdown |

Current boundary: local authorized UTF-8 bytes -> original extraction adapter -> selective Trafilatura engine -> plain text and SHA-256 -> JSON CLI. A second boundary decides crawls: seeds and scope -> `crawling` policy -> injected transport -> bounded decoding -> the same extraction adapter -> in-memory report. The transport and resolver are interfaces without an implementation here; see [Crawl policy](CRAWL-POLICY.md). No live URL fetch, no credentials, no daemon, no storage. Test execution is disposable and read-only with network isolation. Planned: clients -> versioned API -> policy/job orchestration and adapters -> Scrapy retrieval, Trafilatura extraction, Tantivy index, separately authorized SearXNG. Independent index rebuilds from canonical content; ACL and deletion propagation must be implemented before shared collections.
