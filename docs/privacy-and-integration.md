# GoreeCloud Search integration gates

- GoreeShield: public library is explicitly opt-in; no indexing of OpenCloud/Paperless or family records until per-principal ACL enforcement and deletion/revocation tests. Never send private queries to external engines. Search has no query storage; review ingress and upstream logging separately.
- Identity: preview bearer is not a user session. Production requires verified Authentik OIDC or forward-auth, exact audience/issuer, server-side identity and authorization, CSRF, and direct backend denial. Never trust arbitrary identity headers. Do not expose app without qualified gateway.
- Wardveil: immutable image references, separate search and ingest credentials, no direct backend ports, bounded HTTP and MCP, deny cross-origin, no upstream redirects, sanitize result links. External engine result text remains untrusted.
- Mesh: consume versioned POST API only, default to library for agents, explicit confirm_upstream for other scopes; no registration until identity/transport qualification. Launcher remains Brave-only until stable.
- UI: pinned GC UI tokens, responsive scope buttons, strict safe-search default, explicit consent, filter combined results locally. The icon and wordmarks are pinned to the official brand source documented in the README. Verify inclusion and visual acceptance for the exact candidate.
- Recovery: index content is public-only. Test isolated backup/restore before enabling persistence; no production source connectors or credentials are included.
