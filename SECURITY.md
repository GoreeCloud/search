# Security

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.10 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2027-01-02T02:43:24+00:00 |
| Format | UTF-8 Markdown |

Development-only extraction from authorized local HTML, with no network module or URL-fetch interface, plus a crawl command that needs a private operator file. Strict UTF-8, size bounds, plain-text output, no comments/images/links, deduplication disabled. Local qualification uses read-only source, verified wheels, disposable filesystem, clear environment, Linux namespaces and network disabled. CI tests socket denial in-process; that is not a sandbox equivalent. The crawl policy layer implements URL, redirect, DNS and address controls, robots rules and job budgets, and `transports` implements a direct client that connects only to an approved address. Both are tested with synthetic data on loopback only; see docs/CRAWL-POLICY.md. No claim of full SSRF, denial-of-service, parser or penetration-test qualification. `workers` reads each live page in a disposable process with resource limits and a system call filter. `library` keeps each collection in its own owner-only file and overwrites deleted content. Text of crawled pages is untrusted: escape it wherever it is shown. `api` answers on 127.0.0.1 only, and only with a key that names the collection; it returns page text as JSON and keeps no log. It is not meant to be reachable from other devices. `webapp` serves a page for people who have signed in. It trusts the account header of the web server in front, so it listens only on a file socket in a private folder; that web server must check every request and remove the header that visitors send. The page allows no script, and searches sent by other websites are refused. Web search sends words only to the HTTPS service in the settings, verifies its certificate, refuses redirects and reads its answer as untrusted data. Before exposing any service implement tenant ACL, output escaping, retention, audit/recovery and MIPS qualification. Report security problems to GoreeCloud Support, as described under [Report a problem](#report-a-problem).

## Report a problem

Security problems in Search go to **GoreeCloud Support**, like those of every GoreeCloud product. Please don't open a public issue.

1. Open the [private form](https://github.com/GoreeCloud/support/security/advisories/new). Only GoreeCloud can read what you write there. You need a GitHub account.
2. Write "Search", and the version or the commit.
3. Say what happens and how to make it happen again. Leave out passwords, keys and personal data, yours and those of other people.

Support has no server of its own yet. Until it has, this form on GitHub takes its place.
