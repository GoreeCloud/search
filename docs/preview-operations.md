# Private preview operations

The development deployment uses the existing SearXNG instance through its authorized TLS route and a dedicated Meilisearch index. The app publishes loopback only. Do not create a public DNS/Caddy route without separate authentication and authorization qualification.

The preview key is an owner-only development credential, not an Authentik session. Enter it in the browser's Preview access dialog only on an authenticated HTTPS or loopback origin; it is held in JavaScript memory and cleared on reload or lock. API/CLI/MCP use the protected environment. Browser preferences are explicit opt-in and store only appearance, scope and safe-search level. Consent is never persisted. Edge logging and production distributed rate limits are still separate gates.

Logical export: use a dedicated documents.get key restricted to public_documents and index_recovery.py --output NEW_OWNER_PRIVATE_FILE --confirm-public. Refuses >100 records or >256 KiB and existing output; no concurrent writer is allowed during export. Import using the existing explicit index_cli.py dry-run and --apply --confirm-public in a clean index. This is a bounded public-record recovery, not a complete Meilisearch settings/key/volume backup. Do not use to restore private data. Preserve encrypted backups and review recovery before production.
