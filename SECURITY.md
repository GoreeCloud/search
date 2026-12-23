# Security

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.9 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-23T07:10:00Z |
| Format | UTF-8 Markdown |

Development-only extraction from authorized local HTML, with no network module or URL-fetch interface, plus a crawl command that needs a private operator file. Strict UTF-8, size bounds, plain-text output, no comments/images/links, deduplication disabled. Local qualification uses read-only source, verified wheels, disposable filesystem, clear environment, Linux namespaces and network disabled. CI tests socket denial in-process; that is not a sandbox equivalent. The crawl policy layer implements URL, redirect, DNS and address controls, robots rules and job budgets, and `transports` implements a direct client that connects only to an approved address. Both are tested with synthetic data on loopback only; see docs/CRAWL-POLICY.md. No claim of full SSRF, denial-of-service, parser or penetration-test qualification. `workers` reads each live page in a disposable process with resource limits and a system call filter. `library` keeps each collection in its own owner-only file and overwrites deleted content. Text of crawled pages is untrusted: escape it wherever it is shown. `api` answers on 127.0.0.1 only, and only with a key that names the collection; it returns page text as JSON and keeps no log. It is not meant to be reachable from other devices. `webapp` serves a page for people who have signed in. It trusts the account header of the web server in front, so it listens only on a file socket in a private folder; that web server must check every request and remove the header that visitors send. The page allows no script, and searches sent by other websites are refused. Web search sends words only to the HTTPS service in the settings, verifies its certificate, refuses redirects and reads its answer as untrusted data. Before exposing any service implement tenant ACL, output escaping, retention, audit/recovery and MIPS qualification. Report vulnerabilities privately through the repository owner's verified channel; do not post sensitive data in public issues.
