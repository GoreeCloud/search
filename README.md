# GoreeCloud Search

Independent, self-hosted search web application for GoreeCloud. Developer preview 0.4.0-dev; separate post-freeze feature development branch, based on the preserved [Stable acceptance](docs/stable-acceptance.md) candidate. Not stable or publicly deployed. SearXNG handles external searches, Meilisearch handles a separate opt-in **public-document** index. Neither backend is exposed to browser clients. No mobile or desktop application.

## Features
- Web, news, image/video-result links, public-library search and explicit federated mode.
- Responsive, neutral GC UI token-based interface, strict safe search by default, pagination, keyboard focus shortcut, light/dark appearance and partial outage feedback.
- Versioned JSON API, Python CLI, optional owner-local stdio MCP adapter and Mesh capability manifest.
- No query persistence in this app, no third-party assets or automatic thumbnail fetches. Web queries necessarily go to upstream engines. Reverse proxy and engine logging must be separately reviewed. Safe search is best effort, not parental-control certification.

## Run
Requires Python 3.12+; the app binds to loopback by default. The Compose preview requires immutable, reviewed image digests and locally provisioned secrets in .env (never commit). Reuse an approved existing SearXNG endpoint; no duplicate SearXNG service is deployed. Optional compose.mesh.yaml adds a verified private hostname mapping with normal TLS verification. Provision the separate Meilisearch index and keys before enabling app traffic. No default credentials. Do not expose this preview on a public network. Configure a search-only Meilisearch key for the fixed public_documents index and provision that index with explicitly public records (url, title, description, id); private family data is not supported. Explicit owner-local public-only ingestion is available via index_cli.py. No private source connector.

    python3 -m unittest discover -s tests -v
    python3 search.py
    python3 cli.py --scope web --confirm-upstream --json
    python3 cli.py --version

Open http://127.0.0.1:8787. The CLI prompts without echo if query is omitted. SEARCH_URL and optional SEARCH_API_KEY configure CLI/MCP authentication. Do not put sensitive queries on the command line. MCP: configure an owner-local client to launch python3 mcp_server.py. No third-party SDK dependency; bounded stdio JSON-RPC supports initialization and tools/list and tools/call. Default scope is library; external searches require confirm_upstream=true. The optional official Python MCP SDK smoke test verifies the owner-local stdio contract with synthetic data; deployed Mesh interoperability and registration remain separate gates.

API: POST /api/v1/search with JSON {"q":"example","scope":"web","safe":2,"page":1,"confirm_upstream":true}. GET /api/v1/capabilities and /healthz. Health means process liveness only. Sources report ok, partial, unavailable or busy; complete failure returns 503. Input limited to 400 characters, pages 1–10. Browser same-origin checks are not authentication. SEARCH_API_KEY gates all search requests if configured; the browser can enter an owner-local preview key in memory; production requires a qualified Identity gateway. Public deployment, rate-limit enforcement at edge, production HTTP hosting, TLS, Identity, Wardveil validation, backup/restore and Mesh registration are release gates.

## Provenance
Original MIT source. GC UI tokens vendored unchanged from GoreeCloud/gc-ui at 25b873c121c72d0352136d245e5cb66863ba0be1, MIT license in web/GC-UI-LICENSE. Founder approved the displayed Focus Lens icon on December 4, 2026. Exact icon and matching light/dark wordmarks are pinned to the canonical GoreeCloud/brand-assets merge c4744e5bf7dfcb41289a8752a1667f40b05107ba (PR #53). Prior artwork remains in Git history. Upstream LICENSE and NOTICE preserved; branding and trademark rights are separate from Search’s MIT software license. Separate upstream services use their own licenses: https://github.com/searxng/searxng and https://github.com/meilisearch/meilisearch. No private documents, keys, infrastructure configuration, or old repository history imported.

## Public index ingestion

Prepare a mode-0600 UTF-8 JSON file containing a list of up to 100 explicitly public records (url, title, description, public=true). Dry run with python3 index_cli.py --input FILE; apply only after review using --apply --confirm-public and a separately scoped MEILI_INGEST_KEY with documents.add and tasks.get permissions for public_documents. Never reuse the master key. No deletion, crawling or private connector. See docs/privacy-and-integration.md. The CLI now defaults to library and external scopes require --confirm-upstream; API web requests without explicit consent are rejected. Image/video scope returns links, not automatic remote media previews.

The Compose configuration is a qualified-design candidate, not a deployed stack. The non-loopback server refuses startup without a preview bearer of at least 32 characters. Remote CLI endpoints require HTTPS. Combined results use reciprocal rank fusion across source ranks, deduplicating common tracking variants without rewriting destination links. Public-index imports reject private literals, local-only names and URLs with query strings or fragments. They do not prove that submitted text is public; owner review remains mandatory.

## Browser qualification

Run node tests/browser-smoke.mjs with Node 22+ and installed Chrome (CHROME_BIN can identify the executable; CHROME_FLATPAK=1 uses an installed Google Chrome Flatpak). The fixture binds disposable loopback ports, launches a separate headless profile, uses only synthetic public results, and verifies mobile/desktop width, consent, combined results, source filters, partial failures, appearance, and safe result links. This is not a manual accessibility or visual certification.

## Preview access, preferences and recovery

The preview access key is held in browser memory only and cleared on lock/reload. Opt-in settings persist only the allowlisted preferences described below, never queries, keys or consent. In-process search admission is limited to 60 validated requests per minute, not a distributed production limiter. The public index logical exporter is index_recovery.py; see docs/preview-operations.md for limits and recovery.

## Local utilities and service admission

The browser offers a strictly bounded local rational calculator (single binary operation, no evaluation or network) and suggestions only from already returned in-memory result titles. No keystrokes are transmitted and no persistent query history is saved. Optional recent searches are held only in tab memory when explicitly enabled. Editing a query clears external consent and old pagination. Combined search uses reciprocal rank fusion and deduplicates tracking variants without changing actual destination links. See docs/service-admission.md for the explicitly authorized service-to-service route and production Identity/ACL gates; no ingress or private indexing is enabled.

Authenticated diagnostics: python3 cli.py --health (exit 0 when the SearXNG health route responds and the scoped key can search the dedicated public index, 2 when degraded). The library probe uses an empty query and retrieves no document fields; no search query is sent to the external web engine. This is not live search qualification. See [private beta acceptance](docs/private-beta.md). Local arithmetic: python3 cli.py --calculate '0.1 + 0.2' (never calls network; omit expression to avoid shell history).

Web recency filters (day/month/year) are available in the web UI, CLI (--time-range) and MCP/API (time_range). Only the external-web portion is filtered in combined mode, and provider support varies; library-only recency is rejected. See https://docs.searxng.org/dev/search_api.html.

## Public index bundle and media metadata

The new bounded versioned index_bundle.py exports public records plus five allowlisted relevance settings, validates a canonical integrity digest, supports offline dry-run and restores only into an explicitly confirmed empty exclusive index with separate scoped keys. See docs/index-bundle.md. Image/video/news results may show inert provider metadata (resolution, format, author, date where available); no remote thumbnails, iframes or media loading. See https://docs.searxng.org/dev/result_types/main/mainresult.html.

## Machine Identity candidate

Opt-in loopback-only resource-server mode uses fixed HTTPS Authentik introspection and explicit per-operation scopes. See docs/machine-admission.md. Synthetic tests only; no production OAuth enrollment or gateway route. Preview bearer mode is unchanged and mutually exclusive.

Machine callers can provide a separately enrolled access token via SEARCH_ACCESS_TOKEN (mutually exclusive with preview SEARCH_API_KEY). Machine resource-server mode is API-only and loopback-bound until an approved TLS ingress is qualified. The regression suite includes a disposable TLS issuer with no production credentials.

## Local research workspace

Save up to 50 links in the current tab, filter the loaded page by title/domain/snippet, and sort locally by relevance, title or domain. No extra requests or history storage. Saved links are cleared on lock, authorization denial or pagehide. The collection is not a durable bookmark store. Combined results carry separate source variants when merged, so a library-only view uses library content rather than a web snippet. Distinct fragments, unknown query parameters and query order are preserved during deduplication. MCP calculate_local evaluates bounded decimal expressions without calling any backend. Existing search_web remains available. No change to production credentials or routing.

## Advanced controls and offline utilities

Advanced web-only query builder adds exact phrases, site:, excluded word and filetype: locally; review the composed query and explicitly consent before submitting. Provider operator support varies. Explicit JSON collection export saves title and URL only to a user-requested local download; exported files persist independently of session clearing and may be sensitive. Local conversion supports length, mass, volume (US cup/gallon), time, decimal and binary data sizes, and temperatures above absolute zero; use e.g. 1 mi to km or 32 f to c. CLI: python3 cli.py --convert '1 mi to km'; MCP: convert_local with expression. Rational arithmetic truncates at 12 decimal places and indicates approximation. No currency or external services.

## Collection import, shortcuts and public-index management

Import a v1 collection JSON into the temporary tab collection; validate exact fields, HTTP(S) links, a 256 KiB maximum and 50-link merged limit. Existing duplicates remain unchanged, invalid batches are rejected before mutation. No automatic navigation or network. Shortcuts Alt+Q (focus search), Alt+K (shortcut help), Alt+L, Alt+W, Alt+S work outside fields and dialogs, never submit. Unmodified printable characters do not trigger global shortcuts. Owner-local index_manage.py accepts a 0600 JSON file containing exactly one URL, inspects its revision digest by default, and can remove only that public index document using a separate MEILI_MANAGE_KEY scoped to documents.get, documents.delete, tasks.get on public_documents. Apply requires --apply --expected DIGEST --confirm-exclusive-writer; no concurrent writers allowed because Meilisearch does not provide atomic compare-and-delete. Recheck task completion and typed document absence, never blindly retry after uncertain writes. No web/MCP deletion or production change.

## Locale and result presentation

Select an explicit web language/region preference in the browser or use CLI --language en-US and MCP language. The fixed allowlist is validated before sending SearXNG's documented language parameter; library is never locale-filtered, including combined search. Changing locale resets external consent. Result details display inert metadata and a deliberate original-destination link, with no automatic media loads or arbitrary server proxy. Compact layout hides snippets in the list while retaining them in details. Copy link requires an explicit action and browser clipboard support. No image thumbnails are fetched. Provider locale behavior varies.

Type site: followed by a domain prefix to get local domain suggestions from currently loaded web results in web-only scopes. No remote autocomplete or automatic submission.

## Media gallery and local dates

Gallery mode uses metadata cards, not thumbnails. Image/video tiles display available resolution/duration and open the local details panel; no external media loads, proxy or playback. Video duration is optional, validated and inert. For offline date arithmetic use e.g. 2024-02-28 + 1 day or days between 2024-02-28 and 2024-03-01. CLI python3 cli.py --date '2024-02-28 + 1 day'; MCP date_local with expression. Explicit ISO Gregorian dates only, signed end-minus-start difference, maximum addition/subtraction 36600 days, no clock/timezone assumptions.

## Preferences, site search and news ordering

Explicitly save bounded appearance, scope, safe search, language/region, recency, layout, sort and local-suggestion preferences. Legacy three-field preferences migrate to defaults for missing fields; unknown fields are discarded. Reset clears storage and restores defaults. Search this site in web-result details prepares a new site:domain query, never carries forward a private query, and requires a new external consent and submission. News newest sorting is current-page only, using validated ISO calendar dates or UTC dates from timezone-bearing ISO timestamps; unknown dates remain last without invented dates. No article or media fetch. SearXNG image proxy is enabled in canonical infrastructure documentation, but the existing Search gateway does not authorize its path; do not broaden gateway policy or add arbitrary URL fetching.

## Research controls — development candidate

Filter the loaded result page by exact website with per-source counts, reset local filters, and explicitly save all currently visible valid links as an atomic batch (50-link collection limit). Export the temporary collection as plain UTF-8 title/URL text or its existing JSON format. These operations do not fetch more results, contact websites, store queries or persist preferences. Exports may contain sensitive URLs and persist outside the app; keep them private. New development is separate from the frozen staging qualification branch.

### Session comparison and saved-link organization

Select up to three results from the loaded page, then open Compare to review source-provided excerpts and websites side by side (stacked on mobile). No content is fetched or verified by comparison; selections clear with a new search, page, lock or pagehide. Search and sort saved links locally by title or website; exports still include the entire collection in its original added order. No new storage, backend access or production rollout.

### Private research annotations

Saved links support optional notes of up to 500 characters and one category (Reference, To review, Important, Completed or Uncategorized). Use Find and organize to filter by title, hostname, note or category. Annotations stay in tab memory and are excluded from all existing link exports; imported links do not import annotations. Remove a link or clear the collection/session to remove its notes. No automatic persistence or new network requests.

### Offline tools

Open Offline tools for a separate local calculator and text statistics without entering private content into the search field. The calculator supports bounded binary decimal arithmetic and percentages (for example 15% of 240). The same percentage syntax is supported by the CLI --calculate and existing calculate_local MCP tool. Text statistics count whitespace-separated words, Unicode code points, newline-separated lines and UTF-8 bytes, with line endings normalized. The text tool is browser-only and limited to 8192 UTF-16 code units. Dialog inputs clear when closed or when the session is cleared. No added network request or storage.

### Explore websites

Open Result options → Explore websites for a local summary of the loaded page's destination hostnames and web/library membership counts. Filter results instantly, or draft a fresh site-specific web query for a supported hostname. The draft never submits itself and resets external-search consent. Counts do not assess source reliability. No additional network requests or persistent history.

### Optional recent searches

Recent searches is off by default. Explicitly enable it for the current tab to remember up to 20 completed, explicitly submitted query/scope pairs in memory. Revisit restores query and scope only, resets external consent, and requires a new search action. Remove individual entries, clear the list or turn history off. Clearing invalidates pending history captures; locking, leaving the page or authorization failure clears and disables history. History is never written to application storage or exported, and does not change upstream provider retention. No additional network requests or backend permissions.
