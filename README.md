# GoreeCloud Search

*Private search. Independent discovery. Complete control.*

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.6 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T18:07:58Z |
| Format | UTF-8 Markdown |

I direct development of an independent self-hosted search, crawling, scraping, indexing and research platform. It currently contains offline HTML text extraction and a crawl policy layer that decides what a crawl may fetch. A direct transport can fetch approved pages for library callers; each page is read in a disposable sandboxed process. `cli.crawl` crawls named sites and saves a private report, and `cli.library` keeps those pages in private collections and searches them offline. No API, server, UI or production deployment exists yet.

## Local development
Linux x86_64, CPython 3.12 qualification only. In a disposable virtual environment, install the hash-locked binary dependencies, then run tests:
```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r engines/trafilatura/requirements-cp312-linux-x86_64.lock -r crawling/requirements-cp312-linux-x86_64.lock
PYTHONPATH=engines/trafilatura:. python -m unittest discover -s tests -v
PYTHONPATH=engines/trafilatura:. python -m cli.extract < synthetic.html
```
## Crawl a site
Only crawl sites you own or are permitted to crawl. First create the private operator file described in the [crawl policy](docs/CRAWL-POLICY.md), then check the plan and start:
```sh
PYTHONPATH=engines/trafilatura:. python -m cli.crawl https://www.example.org/ --plan
PYTHONPATH=engines/trafilatura:. python -m cli.crawl https://www.example.org/ --output report.json --address-lookup https://address.example.org/
```
`--address-lookup` names a page you trust to report your public address. It is needed only when the host has no public IPv4 address of its own. Press Ctrl+C once to stop and keep the report. The report contains the text of the pages, so treat it as private. `--help` lists the scope and limit options.

## Search what you crawled
```sh
PYTHONPATH=engines/trafilatura:. python -m cli.library add research report.json
PYTHONPATH=engines/trafilatura:. python -m cli.library search research "river bank"
```
[Document library](docs/LIBRARY.md) describes every command, what a collection guarantees and measured performance.

## Isolation and the extraction CLI
For stronger isolation, use scripts/test-isolated.sh with a verified local wheelhouse on a qualified Linux host. `cli.extract` is a development fixture, not a public service; only supply authorized UTF-8 HTML. Do not render returned plain text as HTML. Inputs are limited to 512 KiB and output to 128 Ki characters. The development CLI parses in its own process, without the sandbox.

See [Features](docs/FEATURES.md), [Crawl policy](docs/CRAWL-POLICY.md), [Document library](docs/LIBRARY.md), [Architecture](docs/ARCHITECTURE.md), [Roadmap](docs/ROADMAP.md), [Objectives](docs/OBJECTIVES.md), [Integrations](docs/INTEGRATIONS.md), [Imports](docs/IMPORTS.md), [Security](SECURITY.md), [NOTICE](NOTICE) and [LICENSE](LICENSE). First-party source Apache-2.0; third-party rights remain distinct. Public source does not authorize public runtime.
