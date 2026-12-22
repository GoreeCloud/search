# Changelog

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.2 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T11:37:30Z |
| Format | UTF-8 Markdown |

## 2026-12-22 — crawl policy foundation (unreleased)
Added `crawling`: strict URL admission, public-address checks with DNS pinning and peer verification, robots.txt decisions through Protego 0.7.0, bounded content decoding, and a sequential job with scope, pace, budgets, cancellation and provenance. Whole crawls run against an in-memory site; there is no live transport. Added the required documentation set and AGENTS.md. CI now installs both lock files and runs once per pull request update. The extraction source is unchanged.

## 2026-12-13 — initial development candidate (unreleased)
Selective offline extraction source import, bounded original adapter and CLI, pinned dependency/provenance and test baseline. Initial bwrap exec path failed due to absent /bin alias; corrected to /usr/bin/bash and explicit /bin symlink. Package metadata lookup failed because the selective source is not installed as a distribution; xml.py now uses its existing upstream version constant. Hash-audit virtual environment selected CPython 3.15 wheels; kept CPython 3.12 wheel lock unchanged and audited exact resolved versions without resolver; no known vulnerabilities reported. Re-test all changes in a clean sandbox. No release or deployment.
