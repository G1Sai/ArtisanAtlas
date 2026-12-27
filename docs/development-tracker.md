# Artisan Atlas development tracker

Scope: founder's production-development assignment of 2026-12-27.
Development only: `python-rebuild`. No production database reads, writes,
migrations, DNS changes, paid services or merges to `main` are authorised in
this phase. No real onboarding until the release gates pass. Keep this file
current and record evidence, not assumptions.

| Phase | Status at baseline | Milestone / release gate |
|---|---|---|
| 1 Audit | Baseline inspection completed | Branches reviewed; see [baseline audit](python-baseline-audit.md). Continue reviewing new work. |
| 2 Environment & CI | Local baseline passed; remote CI pending | Python 3.12, pinned runtime requirements, committed initial migration, SQLite tests, audit and production settings checks. Confirm both actual CI jobs pass. |
| 3 Hosting | Open | Official capability review and staging-only compatibility tests, or conventional managed PostgreSQL ADR; no expenditure. |
| 4 Data model | Open | Typed entity registry and specialized records; immutable IDs, integrity, permissions, indexes, appropriate graph constraints. |
| 5 Categories | Open | Configurable categories, typed validated attributes, visibility; seed reference categories only. |
| 6 Traceability | Open | Input/output batch events, quantities, ancestry validation, honest scope. |
| 7 Admin portal | Open | Searchable modules, live aggregate counts, guided issuance workflow with preview and draft links. |
| 8 Authentication | Open | Individual permissions, rate limiting, MFA, expiry, secure account activation. |
| 9 Issuance | Partial | Draft/published/withdrawn baseline, stable IDs and transaction; review/suspend, versioning, issuance roles and concurrency tests needed. |
| 10 QR | Partial | SVG first-party QR route baseline; independent decode, print quality, PNG, PDF, ZIP, staging resolution. |
| 11 Evidence | Open | Claim-level review scope, statuses, document privileges, expiry and evidence history. |
| 12 Consent | Partial | Basic person consent/no-store implemented; structured scope, withdrawal history, all public surfaces, corrections. |
| 13 Storage | Open | Secure private/public separation, validated files, metadata, authorized retrieval and storage ADR. |
| 14 Website | Partial | Existing basic pages and responsive CSS; full routes, directories, accessibility, canonical URLs, sitemap and no fake records. BIMI validated asset preserved. |
| 15 Pricing | Partial | Existing introductory prices retained; usage allowances, seats, taxes, no paid activation until billing and tenancy safe. |
| 16 Contact | Partial | Founder email present; targeted mailto links, no broken form or deliverability changes. |
| 17 Community | Partial | Mission stated, no fictional impact; future financial design only. |
| 18 Security | Partial | HTTPS, strong key/host requirements, DB TLS and session expiry baseline; full abuse/security review, MFA, storage, backup/restore. |
| 19 Tests | Partial | 10 SQLite tests passed at baseline; expand integration, security, relational, QR, accessibility, PostgreSQL and backup restore. |

## Production release gates
- Passing lint, dependency audit, migration check, checks/static collection and full test suites on SQLite and PostgreSQL.
- A staging environment demonstrating authenticated admin login, record creation, issuance, valid independent QR decode and correct public resolution, with database roll-back and access control tested.
- Proven backups/restoration and documented cutover/rollback preserving identifiers, email-related DNS and existing website.
- Founder approvals for legal content, credentials/activation, irreversible production changes and expenditure as applicable.

## Operating notes
Update this tracker with actual tests and commit links as work lands; never
mark a capability complete solely because code was written. No private data
(evidence, credentials, customer or producer records) in the public repository.
