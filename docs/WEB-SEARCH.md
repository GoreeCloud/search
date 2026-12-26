# Web search

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.10 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-26T10:30:00Z |
| Format | UTF-8 Markdown |

No private index can hold the whole web. `gc-search web` therefore asks a web search service that you run or trust, and puts its results and matching pages from your own collections in one list.

```sh
gc-search web solar eclipse 2027
gc-search web --page 2 solar eclipse 2027
```

## Turn it on
It is off until you name a service, with `gc-search setup` or in `~/.config/goreecloud/search/settings.toml`:
```toml
web_search = "https://searxng.example.org/"
web_language = "en-US"
web_engines = "google cse|google, yahoo"
web_last_resort = "mwmbl"
web_search_address = "192.0.2.10"
```
`web_engines` names up to ten engines of the service, in small letters and exactly as the service spells them. They are asked even if the service leaves them out by default, and no others are. Without this line the service chooses. The service ignores a name it does not know, so check with `gc-search web` that each engine appears. Name engines that do not depend on each other: if one refuses, the other still answers.

**A bar between names means "either".** With `google cse|google`, each search asks one of the two, and different words take turns, so each is asked half as often. If that one refuses, fails or finds nothing, the same search asks the other. The list only names them when neither answered. Put engines together that know the same websites. Up to five names can share a place.

`web_last_resort` names one engine that is asked only when all the others together gave no result, for example because they refused. Choose one that welcomes programs. [Mwmbl](https://mwmbl.org/) is open source and non-profit, with an index of its own; it finds less precisely than the large ones.

**Test an engine more than once.** Many answer a server's first search and refuse the next ones, some with a page that claims there are no results. On December 26, 2026, Bing and GMX did that, and Qwant, Yep, Fireball, Fastbot and Zapmeta refused at once.

The last line is only for a service whose name DNS does not answer correctly on this computer. The certificate still has to prove the name.
The service must be a [SearXNG](https://github.com/searxng/searxng) server with an HTTPS address and the `json` format enabled. Remove the line to turn web search off again.

## Engines that refuse
Asking a search engine again right after it has refused only prolongs the refusal. With `web_engines`, Search therefore leaves such an engine out for two hours, and the list says so. Each further refusal doubles that, up to a day; an answer ends it. A slow engine is not left out. An engine with a stand-in also rests after any other failure, and when none of its results has a usable address. At least one engine is always asked, and nothing is asked in the background.

`~/.local/state/goreecloud/search/engine-pauses.json` holds the names and times, never your words. Delete it to ask every engine again at once.

## What leaves this computer
- Only `gc-search web`, the API operation `/v1/web/search` and "The web and my pages" on the [web page](WEB-PAGE.md) send anything. `gc-search search` never does.
- The service receives the words, the language and the page number. It passes the words to search engines such as Google and Yahoo, which see the address of the service instead of yours. Do not search the web for anything you would not want them to read.
- Nothing about your collections is sent: not their names, not their pages, not what matched.
- The words travel in the body of the request, so they do not appear in addresses. Search keeps no history and no log. The [web page](WEB-PAGE.md) remembers answers for a short time, in memory only.

## The list
Both lists are combined by position, with a fixed rule (reciprocal rank fusion): a page that both know about comes higher, and your own page comes first when two are equal. Addresses that differ only in `http` or `https`, `www.` or a final slash count as the same page.

Every result names its sources: `web: google` or `collection: research 12`. When a source of the service does not answer, the list says so, with the reason if it is a known one: asked too often, too slow, refuses this server, or wants proof of a person. "Paused for now" means that the service does not ask that engine for a while. When the service itself does not answer, you still get your own pages.

Titles and excerpts are untrusted plain text. Addresses that the [crawl policy](CRAWL-POLICY.md) would not accept, such as private ones, are left out.

## Known limits
- The results are only as good as the service and the engines it can reach.
- Relevance of the combined list has not been measured. How many ordinary searches own collections could answer can be: see `benchmarks/coverage.py`.
- Search engines limit how often one server may ask. On 2026-12-23 one of them refused for a while after 32 searches in ten minutes; the other went on answering.
- Web results are not saved. Crawl a site to keep its pages.
- Images, news and other categories are not supported.
