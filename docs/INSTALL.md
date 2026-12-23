# Installation

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.10 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-23T19:21:00Z |
| Format | UTF-8 Markdown |

Installing gives one user the `gc-search` command. It needs Linux on x86_64, Python 3.12 or 3.13 with `venv`, Git, and `/usr/bin/ip`. No administrator rights are used, nothing listens on the network by default, and nothing runs in the background unless you turn on [scheduled updates](CRAWL-POLICY.md) the [API](API.md), which other devices cannot reach, or the [web page](WEB-PAGE.md).

## Install or update
From a clone, after checking out the revision you trust:
```sh
python3 scripts/install.py
```
The installer takes the committed files of that exact revision, installs the hash-locked packages, runs the whole test suite there, and only then switches the command over. If anything fails, the version in use stays in use. `--wheels FOLDER` installs from packages you already have, without network access. Make sure `~/.local/bin` is in your `PATH`.

## Set up
```sh
gc-search setup
```
It asks where to keep your collections, which public addresses you own, which page tells your shared address if you have one, and which service searches the web. The last three can be answered with `none`. Enter keeps the answer in brackets, `back` returns to the question before, and Ctrl+C leaves without changing anything. Afterwards it offers to test whether crawls can start and to save a first website. The test asks only the page that tells your address and visits no website.

Run it again to change an answer. It only adds to the operator file; to take an address out, edit the file. The earlier settings stay in a copy beside the new ones. Running services use new settings after a restart.

You can also write the files yourself. The [crawl policy](CRAWL-POLICY.md) describes the operator file, and every line of `~/.config/goreecloud/search/settings.toml` is optional:
```toml
collections = "~/.local/share/goreecloud/search"
operator_networks = "~/.config/goreecloud/search/operator-networks.txt"
address_lookup = "https://address.example.org/"
web_search = "https://searxng.example.org/"
web_language = "en-US"
```

## Use
```sh
gc-search crawl https://www.example.org/ --into research
gc-search crawl https://www.example.org/ --into research --output report.json
gc-search crawl --resume report.json --into research
gc-search search research "river bank"
gc-search web solar eclipse
gc-search list
gc-search --help
gc-search version
```

## Go back, or remove
```sh
python3 scripts/install.py --list
python3 scripts/install.py --use VERSION
python3 scripts/install.py --remove
```
The version in use and the one before it are kept. Removing turns automatic updates, the API, crawls for programs and the web page off and deletes only the program. Turn them off yourself before going back to a version without them. Collections, settings and the operator file stay, wherever they are.

## Protect your collections
Collections are ordinary files, one per collection, and are not encrypted by Search. Include the collections folder in your encrypted backup. A copy taken while a page is being added may be incomplete; `gc-search backup COLLECTION FILE` always makes a complete one. To restore, put a copy back in the folder and run `gc-search verify COLLECTION`.

## Files
| Place | Content |
| --- | --- |
| `~/.local/opt/goreecloud/search` | Program versions |
| `~/.local/bin/gc-search` | The command |
| `~/.config/goreecloud/search` | Settings, the operator file, the schedule, hashes of API keys and the people who may use the page |
| `~/.local/state/goreecloud/search` | Results and progress of scheduled updates, the crawls that programs asked for, which tips people have seen, and, if they turned it on, which websites they open often |
| `~/.config/systemd/user/goreecloud-search-*` | The timer, the API service, the page service and the crawls for programs, only while they are on |
| `~/.local/share/goreecloud/search` | Collections |
