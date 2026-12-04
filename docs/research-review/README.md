# Research controls — December 4, 2026

New development requested by the founder after the previous stabilization sequence. This stacked branch is based on f23c0cdafa069fb54af3103fa2ecbc8f42c46e13; it does not replace the frozen private staging qualification or its approved icon.

- Exact website facet with counts within the selected source, current loaded page only. No automatic requests. Changing source refreshes the available hosts, and a fresh search or lock clears the facet.
- Reset filters clears source, website and local text filter without changing sort, display preferences, query or external consent.
- Save visible results adds the displayed valid title/URL entries atomically, preserves existing duplicates and refuses a batch exceeding the 50-link limit without changing the existing collection.
- Explicit UTF-8 plain text download alongside existing JSON import/export. No query, metadata, timestamp or credential included. Files may contain sensitive URLs and persist independently of the temporary collection. No storage or network operation is performed by the new local filters or save action.

Evidence: 66 Python tests passed; collection tests cover atomic merge, duplicate preservation, invalid entries, overflow and exact text serialization; full Chrome browser smoke includes exact host/source interaction, reset, bulk save, duplicate saving, zero-match handling, explicit text export and unchanged resource count. Six actual synthetic fixture captures at 320, 390 and 1440 CSS pixels; no horizontal overflow. Assistant inspected desktop options, mobile options and populated mobile collection. Existing Focus Lens assets and published UI tokens unchanged. Owner visual acceptance, actual phone rendering, and hosted CI remain separate gates.

Images are actual Chromium captures, not conceptual artwork. The previous visual-review folder records the previous candidate, not this new feature revision.
