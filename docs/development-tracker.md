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

## 2026-12-27 integrated MVP checkpoint

Founder requested deploying as soon as a genuinely viable MVP is verified. Prioritize ordinary admin-operated workflows, not the complete commercial roadmap.

- Baseline commit `a1dc71cfe3553b346dbc69054ccd8e974482b9b7`: 10 SQLite tests, committed initial migration, pinned dependencies, checks, CI.
- Hosting and legacy/recovery ADR `6c380d4a62e708b917e75f046da5a2074bf48df7`: documented D1 transaction rollback mismatch; isolated conventional PostgreSQL staging selected provisionally. No live staging yet. Existing public production home, atlas and pricing responded 200; existing production BIMI path 404 (asset committed but Worker not forwarding it). Do not change production while developing.
- Data model: additive migrations 0002 and 0003, category catalogue, type-specific domain records, scoped consent, typed attributes, event inputs/outputs, relationship validation, ancestry and quantities, evidence/verification, audit and immutable issuance/version records. Integrated local migrations applied and no migration drift. Real PostgreSQL concurrency and deployed integrity pending.
- Core operational admin: model registrations, permission-gated real dashboard counts and draft editing, review/publish/suspend/withdraw lifecycle, consent history/withdrawal and claim review. No unrestricted generic privilege or direct publishing. Evidence metadata deliberately read-only until authorized private storage exists. Guided multi-page wizard, photo/evidence uploads, private retrieval and tenant-account functionality remain open.
- Admin authentication: actual OTP login, password-only rejection, database-backed throttling, secure session settings and restrictions, scoped role provisioning preview. Founder enrollment and recovery on a hosted service remain to be verified.
- Lifecycle: emitted one issuance per passport, versioned state changes, terminal withdrawal, explicit review required, verified local transaction rollback on simulated audit failure. Structured consent enforced in direct and reverse public views, including identity, descriptions, attributes and link permissions, no-store; scoped withdrawals remove visibility. Future work: complete published-content snapshot history and multi-user concurrency test.
- Website: all major directory, trace, category, marketing and support pages, exact prices, founder contact purposes, responsive brand CSS and structural accessibility checks; canonical/sitemap/robots, original BIMI path serves exact asset in local Django. Mobile browser viewport rendering still unverified (headless browser unavailable). Legacy D1 crosswalk/import and route validation remain release gate.
- QR: genuine first-party SVG, PNG, PDF labels/ZIP prototype and independent decode validated; integrated vulnerability audit found CVE-2026-137940 in Pillow 13.0.0, no fixed released version. Remove vulnerable runtime dependencies and re-test before deploying. Do not waive or suppress this finding.
- Actual integrated SQLite run before QR dependency replacement: **67 tests passed**, no skips. Django system check zero, migration consistency clean, 132 static assets, Ruff clean, production checks passed except deliberate subdomain/preload HSTS opt-in warnings. PostgreSQL CI and isolated restore rehearsal must pass on final integrated commit. No live deployment, no private storage verification, no billing, no production changes.
- Free staging blueprint/runbook: explicit free service only, `python-rebuild`, one instance, external isolated PostgreSQL, auto-deploy off, no custom DNS; managed secrets only. Account access and actual deployment required.

Critical next steps: eliminate vulnerable dependencies; integrated tests + audit + hosted GitHub CI green; secure founder activation and staging credentials; deploy separate free staging and exercise real admin/issuance/QR and backup gates. No real production data until private storage and migration/cutover are verified and approved. Future non-MVP items (wizard polish, organization accounts, billing, complete community accounting and independent verification workflows) remain deferred.

Baseline CI follow-up: GitHub Actions run [52148901154](https://github.com/G1Sai/ArtisanAtlas/actions/runs/52148901154) on `6c380d4` completed successfully, including both Django/SQLite and PostgreSQL 16 jobs. This validates the earlier baseline only; repeat final integrated CI and restore rehearsal.

Security audit resolution: replaced Pillow/ReportLab QR rendering with standard-library PNG and PDF generation, without external image/PDF runtime dependencies. Independent ZXing/Poppler tests still decode the generated production-domain QR. Final integrated run (with Pillow and ReportLab physically removed): **67/67 tests passed**, Ruff and system check passed, runtime pip-audit reports **no known vulnerabilities**. Hosted CI/restore and staging account/device verification pending.

Integrated hosted CI [52151693586](https://github.com/G1Sai/ArtisanAtlas/actions/runs/52151693586) on commit `4f8d2fbe04e743968b41c2648ad72cbea148a0a7`: **both SQLite and PostgreSQL 16 jobs green**, including the local synthetic database dump/restore and integrity rehearsal. The actual local Gunicorn HTTP smoke returned 200 for home, pricing, atlas, food category, admin login, CSS, robots, sitemap and exact 16,569-byte BIMI SVG (SHA-256 matched the validated asset). This is not external hosting validation. Free-stage provider account sign-in is pending; founder authorized free signup but device verification is required. Never publish login challenges or credentials.

Founder activation increment: one-time HTTPS setup route, disabled by default, strong managed independent token, CSRF, database-backed rate limiting, restricted ten-minute session, password chosen by owner and actual TOTP enrollment, no user created before successful OTP. Setup fails closed on SQLite/non-HTTPS, locks first-account creation, closes permanently when a superuser exists. Local suite after integration: 77 tests discovered, 74 passed; 3 PostgreSQL-specific race tests skipped locally and require the hosted PostgreSQL job. Staging founder setup and owner credentials remain unexecuted. See staging runbook.

PostgreSQL concurrency follow-up: [CI 52152009194](https://github.com/G1Sai/ArtisanAtlas/actions/runs/52152009194) at `dca1eec` passed both jobs including the new two-writer issuance and opposite-ancestry race tests and repeated restore rehearsal. Public passport pages now include forward/reverse neighbors from explicitly published recorded production events, with consent checks and a non-exact-origin scope notice; targeted domain suite 12/12 passed locally.

Founder activation and event-navigation CI [52152265541](https://github.com/G1Sai/ArtisanAtlas/actions/runs/52152265541) on `ebda809` passed both SQLite and PostgreSQL jobs including PostgreSQL-only concurrency and first-account activation race, repeated backup restore, runtime vulnerability audit and production configuration check. Live Render/Neon staging still awaits founder's GitHub device verification. No production changes.

Private evidence MVP increment: provider-agnostic private storage with verified MFA plus specific upload/download permissions, randomized opaque keys, size and content checking, SHA-256 verification, transaction-aware metadata/audit cleanup, private attachment-only retrieval and fail-closed default. Actual tests use isolated development-only storage; hosted private durable backend not yet provisioned/verified, so staging upload remains disabled by default. Restricted TXT/opt-in static PDF support; no malware-scan or public photo claim. Integration tests: **89 discovered, 86 local passed, 3 PostgreSQL-only races skipped on SQLite**; Ruff/check/migration consistency pass. Latest live-hosting blocker remains GitHub device verification for Render/Neon account connection.

## 2026-12-28 production early-access checkpoint

- Development branch `889966d55d3f7220bf109878de2aa49ef8217241`: [CI 52157269858](https://github.com/G1Sai/ArtisanAtlas/actions/runs/52157269858) passed both SQLite and PostgreSQL jobs. The production-compatible Django app is hosted on Railway with managed Neon PostgreSQL. No paid services or DNS/email changes.
- Actual hosted transactional smoke, using a rollback-only synthetic fixture: password-only login denied, MFA login and protected admin worked, draft was private, review/issue/retry produced one issuance, public route and SVG export worked, suspension/re-review/reissue/withdraw and withdrawn QR denial worked. No synthetic record or user persisted. This is not proof of real producer consent or document verification.
- With founder's explicit launch direction, main's Cloudflare Worker now proxies the supported public routes to Django while preserving the legacy D1 routes, demo, bindings and BIMI. Main `a688105ea7847a1c3137b85f9d56492a107d3e7a` restores the byte-identical root BIMI asset required by the Cloudflare build. Main's edge bridge and rollback notes are in `docs/python-production-bridge.md` on main. Public home and dynamic paths verified; no legacy database migration or deletion occurred. Public home returned HTTP 200 and the Django stylesheet and "Beyond textiles" marker again on December 28. First request timed out; a repeat after the backend woke succeeded.
- Secure founder activation is pending (setup endpoint HTTP 200 at today's check). Never capture the founder's password, TOTP seed or token. Disable bootstrap only after successful owner activation; private evidence uploads and billing remain disabled.
- Guided passport draft start: adds an MFA- and permission-protected admin entry point with a signed, user-bound, expiring form identity and atomic, auditable, retry-safe creation of a private entity + stable passport ID. Validates product category; defaults publication permission off. The following steps remain the existing guarded admin modules: complete type-specific records, relationships, evidence/consent, review and issuance. This is the first wizard increment, not the complete multi-step preview/link/evidence workflow. Four focused regression tests cover creation/retry, direct permission and MFA bypass, malformed/inapplicable inputs, CSRF and public invisibility.

Open: confirm founder activation, actual free-tier usage and transition before trial expires; verified private durable storage, live limited-scope recovery/backups, legacy D1 inventory and migration plan, multi-step issuance completion, production indexing/consent readiness. Continue branch and CI verification without modifying production data or paid infrastructure.

Local regression: 95 discovered, 92 passed, 3 PostgreSQL-specific concurrency tests skipped on SQLite. Ruff and migration consistency checks passed; run remote CI before deployment.

## 2026-12-29 guided completion increment

The authenticated start flow now redirects into an MFA/permission-gated, non-mutating completion workspace, with a return link on Passport admin. It offers anchored links into existing guarded entity, typed-record, category-attribute, relationship, claim, scoped-consent and (only when enabled and authorised) private evidence forms. A bounded staff-only outgoing relationship summary, required-attribute, publication permission and current identity-consent checks, and limited proposed identity/description preview help operators prepare review. Private documents, grantor names, and evidence references are not rendered, and no publication or verification claim occurs. Existing service transitions remain authoritative. The guided links do not replace administrator validation or create a consent grant; actual consent must be obtained independently.

Local isolated checkout: 107 tests discovered, 104 passed and 3 PostgreSQL-only concurrency tests skipped on SQLite, including actual admin relationship add/duplicate rejection and consent evidence-reference round-trip, permissions, no-cache/noindex, GET-only completion, consent omission and public invisibility. Ruff, Django system check and migration consistency check passed. Remote CI and hosted route verification remain pending until the deployment completes. No production records created.

## 2027-01-02 bulk QR operator release candidate

- Rebased the previously tested QR operator workflow onto the current
  production Django branch, including the private enquiry system and the
  simplified public UX. No schema changes, external services, credentials,
  public record changes, or payment changes.
- The Passport admin action prepares print sheets and downloadable QR label
  bundles for 1–100 eligible issued records. It requires verified MFA and
  both passport view/export permissions. The POST endpoint independently
  repeats all eligibility, consent, status, dimensional and CSRF checks.
  Mixed restricted selections fail closed. QR codes carry only the stable
  first-party public URL, not personal identifiers or private evidence.
- Local full regression: 123 discovered, 120 passed, 3 PostgreSQL-only
  concurrency cases skipped on SQLite. Ruff, Django checks and migration
  consistency passed; CI runs the PostgreSQL suite before automatic release.
- Free trial status checked in the authenticated Railway dashboard:
  25 days or $4.92 remaining. The preceding public UX deployment is active
  (sleeping normally when idle). No paid upgrade or account change.
- Customer-facing release gate: mobile-first, accessible controls, visible
  business email alongside direct contact, minimal fields and steps, useful
  copy without placeholder/demo/implementation notes. Explain genuine
  limits concisely; do not fabricate readiness, bookings or evidence.
