# Security

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.1 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-13T19:40:35Z |
| Format | UTF-8 Markdown |

Development-only extraction from authorized local HTML, with no network module or URL-fetch interface. Strict UTF-8, size bounds, plain-text output, no comments/images/links, deduplication disabled. Local qualification uses read-only source, verified wheels, disposable filesystem, clear environment, Linux namespaces and network disabled. CI tests socket denial in-process; that is not a sandbox equivalent. No claim of full SSRF, denial-of-service, parser or penetration-test qualification. Before accepting remote or adversarial content implement worker CPU/memory/time budgets, SSRF-resistant crawling with redirect/DNS controls, robots/policy, tenant ACL, output escaping, retention, audit/recovery and MIPS qualification. Report vulnerabilities privately through the repository owner's verified channel; do not post sensitive data in public issues.
