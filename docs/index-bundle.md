# Public index logical recovery bundle

This is a bounded, public-only logical recovery mechanism, not a database dump or full volume, settings, credentials or encrypted backup. The bundle contains at most 100 public documents, five explicitly allowed retrieval/ranking settings, and a canonical SHA-256 content digest (integrity check, not authenticity). Other settings, including embedders, may contain sensitive configuration and are never exported. Credential recovery must use the existing approved secret and encrypted-backup workflow. No automatic private indexing.

Use owner-only files and an exclusive maintenance window: no concurrent ingestion or settings writer during export or restore. Use a dedicated MEILI_BACKUP_KEY with documents.get and settings.get scoped to public_documents; no master key. Use a separate MEILI_SETTINGS_RESTORE_KEY with settings.update and tasks.get, plus existing distinct MEILI_INGEST_KEY. Target must already exist, be fresh and empty, and belong to a dedicated nonproduction Meilisearch instance. The operator must prove exclusivity; the tool checks current emptiness but cannot prevent an independent concurrent writer.

    python3 index_bundle.py export --output NEW_PRIVATE_FILE --confirm-public
    python3 index_bundle.py restore --input PRIVATE_FILE
    python3 index_bundle.py restore --input PRIVATE_FILE --apply --confirm-empty-exclusive-target

Restore validates format, digest, exact fields, bounds and public designation before a network request; dry run performs no writes. Applied restore awaits settings and document tasks, then compares logical records and allowlisted settings. A failure can leave the fresh target partially populated; inspect task state, preserve evidence, and start from a new verified disposable target rather than blindly retrying. Do not use against existing production data. The settings API uses GET and PATCH /indexes/public_documents/settings (https://specs.meilisearch.dev/specifications/text/0123-settings-api.html).
