# GoreeCloud Search

Independent, self-hosted search web application for GoreeCloud. Developer preview 0.1.0-dev; not stable or publicly deployed. SearXNG handles external searches, Meilisearch handles a separate opt-in **public-document** index. Neither backend is exposed to browser clients. No mobile or desktop application.

## Features
- Web, news, image-result links, public-library search and explicit federated mode.
- Responsive, neutral GC UI token-based interface, strict safe search by default, pagination, keyboard focus shortcut, light/dark appearance and partial outage feedback.
- Versioned JSON API, Python CLI, optional owner-local stdio MCP adapter and Mesh capability manifest.
- No query persistence in this app, no third-party assets or automatic thumbnail fetches. Web queries necessarily go to upstream engines. Reverse proxy and engine logging must be separately reviewed. Safe search is best effort, not parental-control certification.

## Run
Requires Python 3.12+; the app binds to loopback by default. The Compose preview requires immutable, reviewed image digests and locally provisioned secrets in .env (never commit). Before running, verify SearXNG settings and secret environment support against the selected image. No default credentials. Do not expose this preview on a public network. Configure a search-only Meilisearch key for the fixed public_documents index and provision that index with explicitly public records (url, title, description, id); private family data is not supported. Index ingestion tooling and end-to-end upstream tests remain pending.

    python3 -m unittest discover -s tests -v
    python3 search.py
    python3 cli.py --scope web --json
    python3 cli.py --version

Open http://127.0.0.1:8787. The CLI prompts without echo if query is omitted. SEARCH_URL and optional SEARCH_API_KEY configure CLI/MCP authentication. Do not put sensitive queries on the command line. Optional MCP: install reviewed v1 SDK dependencies into an isolated venv from requirements-mcp.txt, then configure your MCP host to launch its Python with mcp_server.py. Not installed or registered by default.

API: POST /api/v1/search with JSON {"q":"example","scope":"web","safe":2,"page":1}. GET /api/v1/capabilities and /healthz. Health means process liveness only. Sources report ok, partial, unavailable or busy; complete failure returns 503. Input limited to 400 characters, pages 1–10. Browser same-origin checks are not authentication. SEARCH_API_KEY gates all search requests if configured; a browser reverse proxy must inject it only after authenticating authorized clients. Public deployment, rate-limit enforcement at edge, production ASGI/HTTP hosting, TLS, Identity, Wardveil validation, backup/restore and Mesh registration are release gates.

## Provenance
Original MIT source. GC UI tokens vendored unchanged from GoreeCloud/gc-ui at 25b873c121c72d0352136d245e5cb66863ba0be1, MIT license in web/GC-UI-LICENSE. No official Search icon yet. Separate upstream services use their own licenses: https://github.com/searxng/searxng and https://github.com/meilisearch/meilisearch. No private documents, keys, infrastructure configuration, or old repository history imported.
