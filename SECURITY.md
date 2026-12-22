# Security

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.2 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-22T11:37:30Z |
| Format | UTF-8 Markdown |

Development-only extraction from authorized local HTML, with no network module or URL-fetch interface. Strict UTF-8, size bounds, plain-text output, no comments/images/links, deduplication disabled. Local qualification uses read-only source, verified wheels, disposable filesystem, clear environment, Linux namespaces and network disabled. CI tests socket denial in-process; that is not a sandbox equivalent. The crawl policy layer implements URL, redirect, DNS and address controls, robots rules and job budgets, tested only with synthetic data and an in-memory transport; see docs/CRAWL-POLICY.md. No claim of full SSRF, denial-of-service, parser or penetration-test qualification. Before accepting remote or adversarial content qualify a transport against the policy contract and implement worker CPU/memory/time budgets, tenant ACL, output escaping, retention, audit/recovery and MIPS qualification. Report vulnerabilities privately through the repository owner's verified channel; do not post sensitive data in public issues.
