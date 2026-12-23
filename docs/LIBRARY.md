# Document library

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.5 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-23T12:30:00Z |
| Format | UTF-8 Markdown |

The library keeps crawled pages in named collections and searches them offline. It never uses the network. To search the web as well, see [Web search](WEB-SEARCH.md).

## Commands
```sh
gc-search add research report.json
gc-search search research "river bank" -flood garden*
gc-search list
gc-search show research 12
gc-search delete research 12
gc-search remove research --confirm research
gc-search verify research
gc-search rebuild research
gc-search backup research copy.sqlite3
```
`gc-search crawl URL --into research` adds pages directly. From a clone, use `python -m cli.main` in place of `gc-search`, with the same `PYTHONPATH` as the tests. Collections are kept in `~/.local/share/goreecloud/search` unless the [settings](INSTALL.md) or `--folder` name another place. Leave the words out of `search` to be asked for them, which keeps them out of the shell history.

All words must appear, except small ones such as "how", "to" and "the". Those count only in quotation marks, in capitals, or when there are no others. Quotation marks keep words together, a leading hyphen excludes, and a final `*` matches beginnings. Accents and capitals do not matter, and English endings are ignored, so `gardens` finds `garden`. A match in the title counts for more.

## What a collection guarantees
- **Evidence:** every page keeps its address, title, text, retrieval time and content hash.
- **Separation:** each collection is its own file, with its own index. No command or query can reach a second one.
- **Consistency:** a page and its index entries change in one transaction. A failed import changes nothing.
- **Freshness:** a newer copy replaces an older one, never the reverse. A page that is gone (404 or 410) or now asks not to be indexed is deleted when the report is added.
- **Economy:** a later crawl into the collection asks only for pages that changed, where the site supports that. The [crawl policy](CRAWL-POLICY.md) explains how.
- **Deletion:** deleted and replaced content is overwritten in the file, in the text and in the index. Copies made with `backup`, crawl reports and older disk snapshots are not affected.
- **Recovery:** the index can be rebuilt from the stored pages with identical results. A backup is a complete collection; put it in the folder under a new name to restore it.

Files are readable only by their owner. Access follows the operating system account until GoreeCloud Identity is integrated.

## Measured performance
`scripts/benchmark-library.py` with 100,000 synthetic pages of about 400 words, one search at a time, on an Intel Core i3-1005G1 laptop with 8 GB of memory and an internal SSD, Python 3.12.3 and SQLite 3.45.1, 2026-12-22:

| Search | Median | 95th percentile | Longest |
| --- | --- | --- | --- |
| One very common word | 160 ms | 241 ms | 262 ms |
| One common word | 29 ms | 86 ms | 140 ms |
| One rare word | 2 ms | 2 ms | 3 ms |
| Two words | 11 ms | 27 ms | 74 ms |
| Three words | 13 ms | 24 ms | 48 ms |
| Phrase of common words | 52 ms | 107 ms | 185 ms |
| Beginning of a common word | 84 ms | 305 ms | 426 ms |
| One word without another | 34 ms | 68 ms | 95 ms |
| **All 800 searches** | **30 ms** | **200 ms** | **426 ms** |

Storing and indexing took 85 s and the file 558 MiB. Deleting one page for good took 7 s, and rebuilding the index 56 s. The machine was also doing other work (load 4 to 7 on four threads). In another run under heavy load (10 to 18), all searches together had a 95th percentile of 444 ms, but very common words reached 552 ms and word beginnings 747 ms.

The adopted target is a 95th percentile under 500 ms. Invented words do not show how relevant results are for real pages; that is not measured yet.

## Known limits
- Deleting or replacing a page rewrites the index, which takes seconds in a large collection. Adding many reports at once costs this once per report.
- Languages written without spaces, such as Chinese and Japanese, are not split into words.
- Word endings are ignored for English only.
- The folder must be on a local disk. Network storage is not tested.
