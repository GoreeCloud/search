# Integration requirements

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.5 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-24T18:00:00Z |
| Format | UTF-8 Markdown |

GoreeCloud UI, Mesh, Identity, Open Sync, Wardveil and GoreeShield are mandatory applicable integration gates. All are planned and unverified in this repository. Browser, Drive, Bookmarks, Launcher, Index, AI, Containers and approved SearXNG are later scoped targets. No existing authority or service is replaced. Verify versioned contracts, scopes, consent, revocation and failure isolation before exposure; do not claim Anchor eligibility.

The [Search API](API.md) is the interface other applications are meant to use. It can also search the web through a SearXNG service that the owner names; see [Web search](WEB-SEARCH.md). The [web page](WEB-PAGE.md) uses the design values and shapes of GoreeCloud UI, copied from its repository; its components are not used. People sign in to the page with GoreeCloud Identity, through [its gate](https://github.com/GoreeCloud/identity/tree/main/gate) in front of it. The API does not use Identity yet: it recognizes local keys and answers on its own computer only.
