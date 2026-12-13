# GoreeCloud Search

*Private search. Independent discovery. Complete control.*

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.1 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-13T19:40:35Z |
| Format | UTF-8 Markdown |

I direct development of an independent self-hosted search, crawling, scraping, indexing and research platform. This clean-slate repository currently contains only a selective offline Trafilatura 2.4.0 extraction source import, original bounded adapter and development CLI, provenance and tests. No crawler, index, federated API, server, UI or production deployment exists here yet.

## Local development
Linux x86_64, CPython 3.12 qualification only. In a disposable virtual environment, install the hash-locked binary dependencies, then run tests:
```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r engines/trafilatura/requirements-cp312-linux-x86_64.lock
PYTHONPATH=engines/trafilatura:. python -m unittest discover -s tests -v
PYTHONPATH=engines/trafilatura:. python -m cli.extract < synthetic.html
```
For stronger isolation, use scripts/test-isolated.sh with a verified local wheelhouse on a qualified Linux host. The CLI is a development fixture, not a public service; only supply authorized UTF-8 HTML. Do not render returned plain text as HTML. Inputs are limited to 512 KiB and output to 128 Ki characters. Resource-constrained worker execution and adversarial corpus qualification are prerequisites for service exposure.

See docs/FEATURES.md, docs/OBJECTIVES.md, docs/ROADMAP.md, docs/IMPORTS.md, docs/ARCHITECTURE.md, docs/INTEGRATIONS.md, SECURITY.md, NOTICE and LICENSE. First-party source Apache-2.0; third-party rights remain distinct. Public source does not authorize public runtime.
