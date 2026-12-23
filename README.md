# GoreeCloud Search

*Private search. Independent discovery. Complete control.*

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.14 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-23T17:09:00Z |
| Format | UTF-8 Markdown |

I direct development of an independent self-hosted search, crawling, scraping, indexing and research platform. The `gc-search` command crawls sites you name within strict safety rules, keeps the pages in private collections and searches them offline. `gc-search web` [searches the whole web](docs/WEB-SEARCH.md) through a service you choose and adds your own pages to the list. Each page is read in a disposable sandboxed process. A read-only [API](docs/API.md) serves programs on the same computer, and a [web page](docs/WEB-PAGE.md) serves people who have signed in. There is no release yet.

## Use it
[Install](docs/INSTALL.md) the `gc-search` command, then:
```sh
gc-search setup
gc-search crawl https://www.example.org/ --into research
gc-search search research "river bank"
gc-search web solar eclipse
```
Only crawl sites you own or are permitted to crawl. `gc-search setup` asks a few questions and writes the settings and the private operator file that every crawl needs; the [crawl policy](docs/CRAWL-POLICY.md) explains why. Add `--plan` to see its scope and limits without any request, and press Ctrl+C once to stop and keep what was read. With `--output REPORT`, a stopped crawl can go on later with `--resume REPORT`. Crawling a site into the same collection again asks only for pages that changed, and `gc-search schedule` does that for the collections you choose. The [document library](docs/LIBRARY.md) page describes collections, search and measured performance.

## Local development
Linux x86_64, CPython 3.12 or 3.13. In a disposable virtual environment, install the hash-locked binary dependencies, then run tests:
```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r engines/trafilatura/requirements-linux-x86_64.lock -r crawling/requirements-linux-x86_64.lock
PYTHONPATH=engines/trafilatura:. python -m unittest discover -s tests -v
PYTHONPATH=engines/trafilatura:. python -m cli.extract < synthetic.html
```

## Isolation and the extraction CLI
For stronger isolation, use scripts/test-isolated.sh with a verified local wheelhouse on a qualified Linux host. `cli.extract` is a development fixture, not a public service; only supply authorized UTF-8 HTML. Do not render returned plain text as HTML. Inputs are limited to 512 KiB and output to 128 Ki characters. The development CLI parses in its own process, without the sandbox.

See [Installation](docs/INSTALL.md), [Features](docs/FEATURES.md), [Crawl policy](docs/CRAWL-POLICY.md), [Document library](docs/LIBRARY.md), [Web search](docs/WEB-SEARCH.md), [Web page](docs/WEB-PAGE.md), [Container](docs/CONTAINER.md), [Architecture](docs/ARCHITECTURE.md), [Roadmap](docs/ROADMAP.md), [Objectives](docs/OBJECTIVES.md), [Integrations](docs/INTEGRATIONS.md), [Imports](docs/IMPORTS.md), [Security](SECURITY.md), [NOTICE](NOTICE) and [LICENSE](LICENSE). First-party source Apache-2.0; third-party rights remain distinct. Public source does not authorize public runtime.
