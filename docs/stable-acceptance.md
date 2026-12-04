# Stable release acceptance — feature freeze

Owner requested stabilization on December 3, 2026. Feature additions are frozen; only corrections, tests, release packaging and qualification are in scope. Version remains 0.4.0-dev until release acceptance. The consolidated candidate is based on the complete reviewed development stack; individual draft PRs are retained for traceability. No automatic merge or version tag.

| Gate | Current evidence / remaining acceptance |
| --- | --- |
| Source admission | Consolidated review against protected main; exact candidate CI and source provenance required. No weakening of branch protection. |
| Offline functionality | Full Python tests, calculator/unit/date parity, bounded collection checks, Chrome smoke, official MCP SDK interoperability, and nonroot static-asset HTTP checks from a restrictive source archive. |
| Request security | Existing consent, bearer, scope, TLS and rate tests are useful; review ambiguous HTTP framing/headers and duplicate JSON keys; bound upstream and request lifetimes; verify overload recovery. Hardening change not yet admitted. |
| Session privacy | Recheck lock, navigation, import lifecycle, authorization failure, persistence exclusions and no automatic external media loading. |
| UI and accessibility | Browser accessibility checks cover all five named dialogs, real keyboard skip link, focus containment and Escape restoration in selected dialogs, 16 light/dark token contrast checks, 320 CSS pixel home/results reflow and access/detail dialog bounds. Global shortcuts now require Alt; unmodified printable keys do not activate actions (WCAG 2.2 SC 2.1.4). The founder approved the Focus Lens icon (central brand merge c4744e5); 17 actual synthetic Chromium captures document the corrected interface. Physical OnePlus USB delivery of 13 routes and 20 synthetic federated results passed. Manual screen-reader, physical browser/touch, independent VFS review and complete application visual acceptance remain open. |
| Private staging | Private staging admitted revision cbb28fb on December 4, 2026 with successful readiness, two actual consented federated probes (20 results, web partial/library OK), 13 static routes, four denial checks and clean stop/restart. Prior 099f6d0 retained stopped (exit 0). Earlier rollback from 6161570 to b0fba8b and return passed on December 3. DuckDuckGo CAPTCHA accounts for the observed partial web response; no provider restriction bypass or engine change. Persistent index and gateway remained unchanged. Qualify each subsequent runtime candidate; full request security, outage and log redaction gates remain open. No scope expansion. |
| Durable recovery | Combined persistent-volume export, restore, source and target restart, exact logical content and relevance, and populated-target denial passed in isolated Meilisearch. Reproducible opt-in drill: PYTHONPATH=. python3 tests/persistent_recovery_smoke.py (reviewed pinned image must already be present). Persistent staging was admitted on December 3 after same-version snapshot restoration, exact index/settings/key-state checks, cross-index denial, recreation and restart. Existing encrypted backup repository passed verified two-file recovery and isolated native engine restore/restart on VPS Mesh. Owner-operated offline recovery on an independently checksum-verified laptop replica passed December 3, 2026, 13:54 UTC; the reviewed snapshot restored byte-for-byte, temporary recovery files were removed, and the encrypted replica remained unchanged. Full off-host engine recovery, geographic separation and recurring Search backup qualification remain open. |
| Identity | Synthetic introspection tests only. Live scoped access token, revocation, token type rejection and human SSO/logout remain unqualified. Owner deferred credential changes. |
| Mesh / MIPS | Manifest and owner-local stdio are not deployed registration. Validate scoped Mesh consumers, GoreeShield privacy, Wardveil security and GC UI integration. |
| Hosting / operations | Approve production domain, TLS ingress, least privilege, edge limits, logs, health, backups and rollback; staging TLS leaf expires 2026-12-17 11:46 UTC. Do not expose preview credentials to public traffic. On December 4 search.goreecloud.com resolved but TLS negotiation failed; the private app has no published host port. No verified owner-authenticated live browser route exists. Phone USB loopback fixture remains synthetic only. An approved owner-authenticated route and human login/logout acceptance are required before live mobile browser use; do not circumvent the existing gateway or extend preview bearer privileges. |
| Final admission | All required gates have exact-source evidence and owner acceptance before protected merge, stable version/tag, artifact publication or production cutover. |

Out of frozen scope: new search features, thumbnail proxy, private family indexing, new credential privileges. Existing Search gateway authorizes only the existing health and search paths. No new route or deployment is implied by this checklist.

## Reproduce the offline gate

```sh
python3 -m unittest discover -s tests -v
node tests/calculator-parity.mjs
node tests/unit-parity.mjs
node tests/date-parity.mjs
node tests/collection-tools.mjs
node tests/browser-smoke.mjs
```

The hosted workflow also runs the official MCP SDK smoke. Use the documented reviewed Python image digest for the container. Record exact commit, test runs and deployment provenance; tests alone do not certify Stable.

Container qualification found that a private archive extraction can create root-owned 0700 brand directories, which prevent UID 65532 from serving the public assets. Normalize only bundled public web files/directories at build time and verify every static route in the read-only isolated runtime. No permission changes to host files or private data.

## Scoped certificate renewal rehearsal

The original private stage leaf was due to expire 2026-12-10 05:07 UTC; its CA expires 2026-12-17 05:07 UTC. Renewal completed December 3; current leaf expires December 17 11:46 UTC and current CA January 2, 2027 11:46 UTC. The old signing key was discarded. Use a new dedicated CA/leaf pair, retain exact old app/edge configuration and public trust material for rollback, verify the expected service hostname and validity, and prepare candidate-local overlapping trust (old + new CA) before switching the private edge leaf. Verify existing health/search and denial cases using synthetic public queries, then remove old trust only after the new route is accepted. On failure restore the old valid pair and old scoped trust; do not bypass TLS, change global trust, or expand ingress. Real staging changes require a reviewed maintenance sequence. The isolated unit test exercises old/new/overlap acceptance, hostname mismatch, old-anchor retirement and rollback; it does not renew the live certificate.

Process lifecycle: the previous container required forced termination (137). The candidate explicitly handles SIGTERM and SIGINT; idle process exit is regression-tested. Actual container shutdown must also pass. The initial process-only drain test revealed truncated client responses. Join admitted HTTP handlers before upstream-pool shutdown; a controlled in-flight library request now returns a complete HTTP 200 and the process exits 0. Total upstream request deadlines and worst-case shutdown latency remain separate acceptance requirements.

## Manual accessibility acceptance (owner-local synthetic fixture)

Use only a disposable loopback fixture and synthetic results. With an actual screen reader, verify the page heading and landmarks, skip link, query and consent labels, scope pressed state, result count/status announcements, result-link/action names, dialog entry and Escape focus return, keyboard-only navigation, and zoom/reflow in both themes. Verify ordinary typing and speech-generated printable characters cannot trigger document shortcuts. Do not use private queries or production keys. Record assistive technology/browser versions, observations and any failures; browser accessibility-tree checks do not substitute for a human screen-reader test.

## Packaging correction

The Dockerfile defaults to the same reviewed immutable Python digest already used by hosted CI; explicit Compose digest selection remains required. This corrects the empty default build-argument warning without changing the runtime base or container isolation. Requalify default and explicit pinned builds before claiming equivalence.

## Runtime package inventory

The reviewed runtime has an offline, deterministic installed-package inventory using its existing dpkg-query and Python distribution metadata. CI runs the inventory twice under UID/GID 65532, network disabled, read-only root and all capabilities dropped, compares exact bytes and records a SHA-256 and package counts. This is package inventory evidence only, not a complete SBOM, signed provenance, vulnerability audit, license review or proof of absence of malware. No scanner database or third-party scanner is installed by this check. Compare inventory and image identity at each new qualification; do not treat an old inventory as evidence for a different image.
