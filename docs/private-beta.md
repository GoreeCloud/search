# Private beta acceptance

This is a qualification checklist, not proof of beta acceptance. Keep this
build a developer preview until the open gates have evidence for the exact
source and staged configuration. Do not publish a beta or route production
traffic based on test-only results.

| Gate | Evidence needed at the candidate revision |
| --- | --- |
| Source and API | Protected review, unit and loopback integration tests, web and CLI checks, and official MCP SDK stdio interoperability. |
| Private staging | An explicitly approved isolated target, exact reviewed artifacts, verified branding, loopback-only app binding and private authenticated access. No new public listener or direct engine port. |
| Web search | Browser/API search through the authorized app network and TLS SearXNG service route. Verify consent, credential revocation and denial from unauthorized callers; use only synthetic public queries. Health alone is insufficient. |
| Public library | Dedicated fresh `public_documents` index. Demonstrate distinct least-privilege search, ingestion, and backup keys, explicit public-only admission, and fresh-index logical restore with comparable results. No family data or private connectors. |
| Identity, Mesh and privacy | Verify applicable access controls, audit redaction and upstream query handling; do not treat the owner preview bearer or a tool manifest as production Identity or Mesh enrollment. |
| Experience and operations | Verify keyboard flow, accessibility, partial and full outage behavior, limits, rollback to the previous reviewed build, and removal of disposable state. |
| Evidence and release | Record exact commit, test outcome and limitations in the owning records; review historical secret alerts without exporting them. Obtain required acceptance before changing version labels or routes. |

## Reproduce local checks

Run the test suite and browser smoke documented in the README. For official
SDK interoperability, use a disposable virtual environment with
`mcp==2.3.0` and run `python tests/mcp_sdk_smoke.py`. That test uses only
synthetic loopback data and does not install an SDK dependency in the app.

The app's authenticated readiness endpoint distinguishes a denied or missing
public index from a healthy Meilisearch process. The SearXNG health check never
sends a web query. Neither probe replaces end-to-end staging qualification.

For a live local index check, run `python tests/meili_readiness_smoke.py
/path/to/verified/meilisearch` with the independently verified Meilisearch
1.35.1 executable. The test uses a disposable loopback instance and confirms
the missing-index, authorized-index and invalid-key states without accessing
the deployed service or loading family data.
