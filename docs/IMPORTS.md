# Import and provenance register

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.5 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-23T07:10:00Z |
| Format | UTF-8 Markdown |

## Trafilatura
Upstream https://github.com/adbar/trafilatura, v2.4.0, exact commit 195a969613c8f262128b7238b534d372a56db2f5. Selected package extraction modules and runtime data only; source checksums and modifications in engines/trafilatura/provenance.json. The excluded modules are cli, cli_utils, downloads, feeds, meta, sitemaps and spider; no fetched web-page fixture corpus, examples, upstream packaging/front-end or network-specific tests redistributed. Upstream test checkout remains separate for private additional qualification; original synthetic regression tests supplement rather than replace that corpus. Modified __init__.py removes download exports, and xml.py uses the vendored version constant instead of requiring installed distribution metadata. License and embedded BSD, Apache and TEI notices preserved. No unrelated upstream source ownership claimed.
The exact CPython 3.12 Linux x86_64 wheel lock is platform-specific; all eleven wheel hashes matched their non-yanked PyPI publication metadata, license metadata/files identified, version-only pip-audit 2.10.1 found no known vulnerabilities (not a complete security audit). No dependency wheel binaries redistributed. Full dependency source/security review, upstream suite qualification and cross-platform packaging remain open.
The lock also names the CPython 3.13 wheels of the three compiled packages, at the same versions. Their hashes matched the PyPI publications on 2026-12-23.
## GoreeCloud UI and brand assets
`webapp/static/tokens.css` is an unchanged copy of `src/tokens.css` from https://github.com/GoreeCloud/gc-ui at 932c23103b59e605cf5aa2f6b20b14e1db71cc26, MIT; its license is `webapp/static/GC-UI-LICENSE`. `webapp/static/icon.svg` is an unchanged copy of `products/search/app-icon.svg` from https://github.com/GoreeCloud/brand-assets, Apache-2.0. Both are first-party.
## Protego
Runtime dependency of `crawling`, not vendored: protego 0.7.0, BSD-3-Clause, pure Python, the robots.txt parser used by Scrapy (https://github.com/scrapy/protego). The lock pins one wheel whose hash matches its non-yanked PyPI publication. Its source was read in full before use: no file, process or network access. No advisory was listed by PyPI or OSV on 2026-12-22. The adapter bounds file size and parsing work.
## Candidate engines not imported
Scrapy 2.20.0 at 4a421e451845ac0b3047402e43dc285a37ca7664 was reviewed on 2026-12-22 as the crawl transport and not selected for that role. Its default handler connects by host name through a resolver shared by the whole process, so an approved address cannot be pinned per request; certificate verification is off by default; and it needs 26 direct dependencies, including Twisted. The standard library meets the contract with none. Scrapy remains a candidate for scheduling and link discovery.
 Tantivy Python 0.27.0 at 8ce402400ad7d879d46e69055901e2c9ceafc9e7 was reviewed on 2026-12-22 and not selected for the first index. Its own source is sound: MIT, no unsafe Rust, no network or process access, and published to PyPI with provenance. Its release locks 184 other packages. Four of them had six open RustSec vulnerability advisories between them, and one was unmaintained. From their descriptions none appears to affect this use; that was not confirmed in the Tantivy core source. With 100,000 synthetic pages it was faster (95th percentile 11 ms against 93 ms for SQLite FTS5 in the same run) and its index smaller, but SQLite meets the adopted target, adds no dependency, and keeps pages and index in one transaction, so deleted pages cannot remain searchable. The index can always be rebuilt from the stored pages, so this choice can be changed later. The binding depends on Tantivy 0.27.0, candidate core commit 67889269cae67063c372bc236b102d632a021568, not original 0.26.1. SearXNG service remains independent; optional Playwright and alternative engines require later evidence. Do not import or execute additional engines until scoped license/source/dependency/security qualification.
