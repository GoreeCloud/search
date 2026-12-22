# Import and provenance register

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.3 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T12:02:07Z |
| Format | UTF-8 Markdown |

## Trafilatura
Upstream https://github.com/adbar/trafilatura, v2.4.0, exact commit 195a969613c8f262128b7238b534d372a56db2f5. Selected package extraction modules and runtime data only; source checksums and modifications in engines/trafilatura/provenance.json. The excluded modules are cli, cli_utils, downloads, feeds, meta, sitemaps and spider; no fetched web-page fixture corpus, examples, upstream packaging/front-end or network-specific tests redistributed. Upstream test checkout remains separate for private additional qualification; original synthetic regression tests supplement rather than replace that corpus. Modified __init__.py removes download exports, and xml.py uses the vendored version constant instead of requiring installed distribution metadata. License and embedded BSD, Apache and TEI notices preserved. No unrelated upstream source ownership claimed.
The exact CPython 3.12 Linux x86_64 wheel lock is platform-specific; all eleven wheel hashes matched their non-yanked PyPI publication metadata, license metadata/files identified, version-only pip-audit 2.10.1 found no known vulnerabilities (not a complete security audit). No dependency wheel binaries redistributed. Full dependency source/security review, upstream suite qualification and cross-platform packaging remain open.
## Protego
Runtime dependency of `crawling`, not vendored: protego 0.7.0, BSD-3-Clause, pure Python, the robots.txt parser used by Scrapy (https://github.com/scrapy/protego). The lock pins one wheel whose hash matches its non-yanked PyPI publication. Its source was read in full before use: no file, process or network access. No advisory was listed by PyPI or OSV on 2026-12-22. The adapter bounds file size and parsing work.
## Candidate engines not imported
Scrapy 2.20.0 at 4a421e451845ac0b3047402e43dc285a37ca7664 was reviewed on 2026-12-22 as the crawl transport and not selected for that role. Its default handler connects by host name through a resolver shared by the whole process, so an approved address cannot be pinned per request; certificate verification is off by default; and it needs 26 direct dependencies, including Twisted. The standard library meets the contract with none. Scrapy remains a candidate for scheduling and link discovery.
 Tantivy Python 0.27.0 at 8ce402400ad7d879d46e69055901e2c9ceafc9e7 depends on Tantivy 0.27.0, candidate core commit 67889269cae67063c372bc236b102d632a021568, not original 0.26.1. SearXNG service remains independent; optional Playwright and alternative engines require later evidence. Do not import or execute additional engines until scoped license/source/dependency/security qualification.
