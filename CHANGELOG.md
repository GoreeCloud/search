# Changelog

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.39 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2027-01-02T14:01:48+00:00 |
| Format | UTF-8 Markdown |

## 2027-01-02 — outlines while Search looks (unreleased)
While the server looks for results, the page shows their outlines, and the lens of Search goes over them. Before, it stood still until the results came. The words stay in the box, a quick answer shows no outlines, and going back leads to the page as it was. Without scripts, everything works as before. The waiting announcement lives outside the busy content and is cleared when the original view returns.

## 2027-01-02 — installable, and open without a connection (unreleased)
Search can be installed in a window of its own. Without a connection, or while the server is away, a page of Search says so instead of the error page of the browser. The words of a search stay in the box, and "Only my pages" stays chosen, so a later try sends no words to the web that were not meant for it. Other pages open by themselves when Search can be reached again. Searches and changes are never repeated by themselves.

- The device keeps five files of Search that are the same for everybody. It keeps no words, results, saved pages or accounts.
- The page now has one small script. The rules for scripts name this file and allow nothing else, and everything works with scripts turned off.
- The offline page has a drawing of its own: the thread between the lens and the cloud of stars has come apart. Its ends reach for each other twice, then rest.
- A new version is taken over completely or not at all. `--withdraw-offline` takes a faulty one off every device.
- **This needs three more paths in the web server; see `docs/WEB-PAGE.md`.** With older rules, everything else works as before.

## 2027-01-01 — automatic website refresh tests (unreleased)

The refresh test compared a saved page from a fixed date with the real clock. It began failing once the page was over a week old. The tests now use a controlled clock and check one second before, exactly at and one second after seven days. They also verify that opening an old link after turning off automatic additions queues no refresh. Runtime behavior is unchanged.

## 2026-12-26 — security updates in the container (unreleased)
The container starts from a newer Python image with current Debian packages. The package installer `pip` is removed after the build, because the page never uses it and it carries older copies of libraries. Build the image again to get this.

## 2026-12-26 — animations of its own (unreleased)
When results open, the lens of the sign-in page crosses the sky, gathers ten scattered stars and joins them into a cloud. It takes three seconds, behind the page: the list is there from the start. When nothing is found, the lens looks to the left and to the right, then rests. "Nothing found" is now a heading of normal size.

There is still no script; styles do all of it. People who ask their device for less movement see the finished picture at once. Further lists of the same search stay still.

## 2026-12-26 — a last resort (unreleased)
`web_last_resort = "mwmbl"` names one engine that is asked only when all the others gave no result, so a refusal of the large engines no longer ends in an empty list. The examples name Yahoo instead of Bing, because Bing answers a server with "There are no results" after a few searches.

## 2026-12-26 — engines that stand in for each other (unreleased)
`web_engines = "google cse|google, yahoo"`: engines with a bar between them take turns, so each is asked less often. When one refuses, fails or finds nothing, the same search asks the next one, and the list names them only when none answered. An engine whose results have no usable address rests like one that refused. Settings without a bar work as before.

## 2026-12-26 — reports of the Firefox add-on (unreleased)
Fixed: with the rules for GoreeCloud Identity, the web server takes away every header that starts with `X-GoreeCloud-`, so the reports of the Firefox add-on would have been refused. The add-on now uses `X-Search-Add-On`, and a test compares the two. The add-on needs version 0.1.1; no earlier one was ever installed.

## 2026-12-24 — signing in with GoreeCloud Identity (unreleased)
The page works with the sign-in gate of GoreeCloud Identity and no longer with Authentik. **This needs changed rules in the web server; see `docs/WEB-PAGE.md`.** For people, nothing looks different: the page before signing in, the button, and a search that goes on right after signing in stay as they are.

`gc-search site person move` gives a person another account and keeps their settings. Accounts get a new identifier when the sign-in service changes.

## 2026-12-24 — a new look shows at once (unreleased)
Fixed: browsers keep the style files for an hour, so after an update they could show new pages in the old style. The address of a style file now changes with its content. The rules of the gateway stay the same.

## 2026-12-24 — the look of the sign-in page on every page (unreleased)
Every page now has the sky of the sign-in page behind its top, light and dark, and every step of the introduction has a drawing that explains it: where words go, what is kept, and how to write a search. "My websites" is a compact list whose symbols show what is waiting, being read, saved or refused; the same is said in words. Pages, saved text and searches work as before, still without script. Not yet tried on a real phone.

When a website could not be read, "My websites" now gives the reason that occurred most often, and says when the website sends visitors to another address or its page is too large.

## 2026-12-24 — an icon on the home screen (unreleased)
Search now has icons for the home screens of iPhones and Android, a web app manifest, a tab icon for browsers that do not show SVG icons, and a browser bar in the color of the page, light and dark. The gateway needs a longer list of open files; see `docs/WEB-PAGE.md`. Not yet tried on a real phone.

## 2026-12-23 — a sign-in page of its own, and searches from other apps (unreleased)
The page names search engines as people know them, such as Google instead of "google cse". The command keeps the names that the settings use.

Before signing in, people now see a page of Search with its icon and artwork and one button. Whoever is signed in already does not stop there. The search that somebody came with runs right after signing in. The web server needs changed rules for this; see `docs/WEB-PAGE.md`.

Fixed: `/search?q=WORDS`, which GoreeCloud Launcher opens, led to "There is no such page". It searches now, and browsers can offer Search as a search engine through `/opensearch.xml`.

## 2026-12-23 — websites you open often (unreleased)
People who keep websites can let Search add those they open often: a website opened on three different days within 30 is added to "My websites". It is off until a person turns it on. Only names of websites and days are remembered. Banks, health, mail, shopping, dating and adult websites, sign-in pages and very large platforms are left out by their names. A website that is removed does not come back, one that gives no page disappears again, and copies older than a week are read again when the website is opened. An add-on for Firefox can report names for websites opened outside of Search.

## 2026-12-23 — sparing engines that refuse (unreleased)
When a search engine refuses, Search now leaves it out for two hours and says so. Each further refusal doubles that, up to a day, and an answer ends it. At least one engine is always asked, and none is asked just to find out. This needs `web_engines` in the settings. The command, the API and the web page share one private file with names of engines and times.

## 2026-12-23 — why an engine did not answer (unreleased)
`gc-search web` and the web page now say why an engine did not answer, such as "asked too often, paused for now", when the web search service names a reason that Search knows. Other texts of the service are not repeated. The API is unchanged.

## 2026-12-23 — web page in a container (unreleased)
`deploy/` has the files to run the web page with Docker Compose, without privileges, ports or changeable files of its own; docs/CONTAINER.md explains it. Crawls and updates stay outside. A page now refuses to start when another one already serves its socket; before, it took the socket over. `gc-search jobs on` leaves a mark so that a page in a container knows that crawls are carried out.

## 2026-12-23 — introduction and tips on the web page (unreleased)
The first visit to the web page now starts with a short introduction of two or three steps that says only what this person can do. It can be skipped, and its last step is a real search. Results and "My websites" show one tip each until it is closed. "Show them again" under Help brings everything back. Search remembers for each account only which of these were seen, in a private file, and forgets it when the person is removed. A search that another application opens is not interrupted.

## 2026-12-23 — guided first setup (unreleased)
`gc-search setup` asks four or five short questions and writes the settings and the operator file, which had to be made by hand before. It explains each choice first, saves nothing before the last answer, and keeps the earlier settings in a copy. Then it can test whether crawls can start and lead to a first saved website and search. It starts by itself when `gc-search` is run without anything else for the first time in a terminal. Later runs keep every answer that is confirmed with Enter. `gc-search web`, `crawl` and `list` point to it, or to the next step, when something is missing.

## 2026-12-23 — going back to results (unreleased)
On the web page, results now have an address of their own, without the words in it. Going back or loading them again works without a warning and without another search. The same search within ten minutes does not ask the web again. Both are kept in memory only and only for the same person.

## 2026-12-23 — questions find own pages (unreleased)
Small English words such as "how", "to" and "the" no longer have to appear in own pages, so "how to unclog a drain" finds a page about drains that never says "how". They still count in quotation marks, in capitals, and when there are no other words. `benchmarks/coverage.py` measures, with a fixed list of invented searches, how many searches own collections answer and which websites would add the most.

## 2026-12-23 — websites from the page (unreleased)
People with the new permission `--websites COLLECTION` get the page "My websites": they add a website by its address, follow how it is read, see what is saved, read it again, stop it, and remove it after a question. The page only writes to the queue of `gc-search jobs`. Collections can now hold a list of chosen websites; earlier versions ignore it. Earlier versions also drop the permission when they save the list of people.

## 2026-12-23 — crawls through the API (unreleased)
API version 1.2: programs on this computer can start, follow, list and cancel crawls. This needs a key made with `--crawl COLLECTION`, which does not include reading. The listening service only writes to a private queue; the new `gc-search jobs` carries crawls out in a separate process that systemd starts when something waits, one at a time and under the same rules as every other crawl. Crawls survive restarts. It is off until `gc-search jobs on`. Internally, scheduled updates and these crawls now share the code that runs a crawl in the background.

## 2026-12-23 — chosen web engines (unreleased)
The new setting `web_engines` names the engines that the web search service is asked for, so that web search does not depend on a single one and engines that always refuse are not asked. Without it nothing changes. Versions before this one do not know the setting: remove the line before going back to them.

## 2026-12-23 — web page with sign-in (unreleased)
Added `gc-search site`: a page to search the web and saved pages from any browser. A web server in front checks the sign-in of every request, and Search serves only the accounts on its own list. It listens on a private file socket, uses GoreeCloud UI design values, and works without any script. Added support for Python 3.13 and the setting `web_search_address`. The API, the command and the page now share one search and one limited server.

## 2026-12-22 — web search (unreleased)
Added `gc-search web` and the API operation `/v1/web/search` (API version 1.1): results of a SearXNG service that the owner names in the settings, combined with pages from the own collections in one list. Every result names its sources. It is off until a service is named, only these two send a query, and API keys need a separate permission. If the web cannot be searched, own pages are still found. Fixed: a page could be lost as "connection failed" when its server hung up right after answering, because the address of the server was read too late.

## 2026-12-22 — search API (unreleased)
Added version 1 of the API, defined in `api/openapi.json` before it was written: list collections, search, and return one page. It only reads, listens on `127.0.0.1` alone, and answers nothing without a key. Each key names the collections it may read; other collections look like missing ones. `gc-search api` makes and removes keys and runs the service, which is off by default. Collections can be opened for reading only, with a time limit. Removing the program turns the service off first.

## 2026-12-22 — scheduled updates (unreleased)
Added `gc-search schedule` and `gc-search update`. Only collections added to the schedule are ever updated, each with its own interval, scope and limits. A run that reaches its limits goes on the next time. `schedule on` writes a restricted systemd user timer that looks for due updates every hour; it is off by default. Failed and missing updates are shown by `schedule`, `list` and `search`. Options of `crawl` must now be written in full. Removing the program turns the timer off first.

## 2026-12-22 — continued crawls, sitemaps and changed pages (unreleased)
`crawl --resume REPORT` goes on where an earlier crawl stopped, without asking for finished pages again. Sitemaps named in robots.txt are read in the sandboxed worker once no linked page is left. A crawl into a collection asks only for pages that changed since they were kept, using their `ETag` or `Last-Modified` value; `--refetch` reads everything. Collections keep these values and page links in an additional table, and earlier versions can still use such collections. Reports have additional fields and the same schema name.

## 2026-12-22 — installed command (unreleased)
Added `scripts/install.py` and the `gc-search` command, which combines crawling and collections. `crawl --into COLLECTION` adds pages directly, and `--output` is optional then. An optional settings file holds the collections folder, the operator file and the address lookup. An update runs the test suite before switching, the previous version stays available, and removal keeps all data.

## 2026-12-22 — document library (unreleased)
Added `library` and `python -m cli.library`: crawl reports become private collections that are searched offline. A collection is one SQLite file whose pages and full-text index change together; it can be verified, rebuilt and backed up, and deletion overwrites content. Pages, reports and the isolated worker now carry the page title. Tantivy was reviewed and measured, and not selected for the first index; docs/IMPORTS.md gives the reasons.

## 2026-12-22 — automatic shared address (unreleased)
A crawl from a home connection no longer stops when the provider has changed its public address. The looked-up address is denied for that crawl, so it needs no entry in the operator file. The lookup stays required.

## 2026-12-22 — crawl command (unreleased)
Added `python -m cli.crawl`: it crawls the hosts of the given start pages within shown limits and saves a private JSON report. One interrupt stops after the current page and keeps the report. A live crawler on a host without its own public IPv4 address now needs an address lookup, and does not start when the current address is missing from the operator file.

## 2026-12-22 — isolated document worker (unreleased)
Added `workers`: each page of a live crawl is parsed in its own process with CPU, memory, time and output limits. A system call filter removes access to files, network and processes before the page is read, and the crawler validates the answer. `Crawler` now takes its document reader as a required argument, and live crawlers always use the isolated one. A page that breaks a limit is recorded and the job continues.

## 2026-12-22 — pinned transport (unreleased)
Added `transports`: a direct HTTP/1.1 client on the standard library that connects only to the approved address, and the assembly of live crawlers. Live crawlers also deny the networks of their own host and require a private file naming the operator's public networks. Transport failures now carry a specific reason, and an oversized page counts against the byte budget instead of its host. Scrapy was reviewed for this role and not selected; docs/IMPORTS.md gives the reasons. There is no live crawl command.

## 2026-12-22 — crawl policy foundation (unreleased)
Added `crawling`: strict URL admission, public-address checks with DNS pinning and peer verification, robots.txt decisions through Protego 0.7.0, bounded content decoding, and a sequential job with scope, pace, budgets, cancellation and provenance. Whole crawls run against an in-memory site; there is no live transport. Added the required documentation set and AGENTS.md. CI now installs both lock files and runs once per pull request update. The extraction source is unchanged.

## 2026-12-13 — initial development candidate (unreleased)
Selective offline extraction source import, bounded original adapter and CLI, pinned dependency/provenance and test baseline. Initial bwrap exec path failed due to absent /bin alias; corrected to /usr/bin/bash and explicit /bin symlink. Package metadata lookup failed because the selective source is not installed as a distribution; xml.py now uses its existing upstream version constant. Hash-audit virtual environment selected CPython 3.15 wheels; kept CPython 3.12 wheel lock unchanged and audited exact resolved versions without resolver; no known vulnerabilities reported. Re-test all changes in a clean sandbox. No release or deployment.
