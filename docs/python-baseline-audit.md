# Django baseline audit — 2026-12-27

## Reviewed scope and architecture

- `main` verified at commit `7c0ce420941fb0eed645708f9d99a4030fbb9226` (existing Worker website plus BIMI asset). `python-rebuild` initially `c7f1b2c7f2fcba786462de7351bd5c1ef48ac306`, whose sole diff from main was the 30-file `python_app/` Django MVP. Existing production was never changed.
- Inspected all Python source, migrations directory, settings, URL routing, WSGI, admin, views/services, templates, CSS, README, Docker and requirements, Wrangler configuration and two legacy SQL migrations.
- Conventional Django 5.2 monolith: models for Entity, Passport, Relationship, Claim and AuditLog; Django auth/admin and template-rendered public views, qrcode SVG; SQLite development only or PostgreSQL production, WhiteNoise static serving and Gunicorn WSGI container.
- Existing Worker/D1 schema and Django ORM schema are distinct. Worker SQL migrations create public records, product-contributor and batch links with consent flags and SQLite REAL quantities; existing docs refer to manual migration history. Production D1 has not been accessed. Do not apply old SQL to PostgreSQL or Django migration history to D1.
- No real records seeded. Historical BIMI asset copied byte-for-byte into Django static tree, serving a direct `/bimi.svg` route.

## Initial observed results
Python **3.12.16** in a fresh isolated virtualenv. Dependencies installed from original requirements. Django 5.2.20. `manage.py check`: 0 issues. Original Django app had no initial migration (only `__init__.py`); generating it produced five model tables. `manage.py migrate`: all built-in and application migrations applied locally on an empty SQLite database. Original test suite then passed **5/5**, 0.839 sec; no claim of actual production data compatibility. Initial lint detected import and compressed-style issues. Initial deployment check reported HSTS subdomains/preload warnings (domain-wide changes intentionally not enabled). Initial static collection copied 128 files.

## Baseline changes
- Generated versioned `atlas/migrations/0001_initial.py`. Added exact tested requirements pins, dev lint and audit tools, local-data/secrets ignore rules, consistent formatting/lint and explicit reproducible developer commands.
- Hardened production configuration: strong managed secret required; explicit allowed hosts; valid HTTPS public origin; PostgreSQL required with TLS; one-hour session inactivity expiry, secure cookies and baseline security headers. No enabling HSTS preload/domain-wide policy without review. Deployment check accepts only those two explicit optional warnings; all other warnings/errors fail.
- Prevent public directory caching of consent-sensitive lists, prohibit republishing a withdrawn ID and validate normal Relationship saves rather than only relying on admin form validation; preserve original QR permission gate. This is not full lifecycle/authorization or graph integrity hardening.
- CI will run SQLite and PostgreSQL 16 services, migration consistency, automated tests and static collection, source lint and dependency security audit. CI PostgreSQL is ephemeral, not production.

## Actual baseline validation
- `manage.py check`: **0 issues**.
- `manage.py makemigrations`: generated 0001; `makemigrations --check --dry-run`: **no changes detected**.
- `manage.py migrate --noinput`: all migrations applied successfully locally; rerun no migrations to apply.
- `manage.py test`: **10/10 passed** in 1.801 seconds, including reverse discovery, withdrawal, no-store consent search, private QR access, invalid relationship rejection, immutable ID, BIMI SHA-256.
- `ruff check`: **passed**.
- `python -m pip check`: **no broken requirements**.
- `pip-audit -r requirements.txt`: **no known vulnerabilities found** at check time; this is advisory coverage, not a security certification.
- `manage.py collectstatic --noinput`: **129 assets**, development and production settings.
- `scripts/check_production.py`: **no unexpected warnings/errors**; documented W005/W021 only; settings simulated with temporary non-production credentials, no database connection.
- No local PostgreSQL server or Docker CLI available; real PostgreSQL test awaits CI. CI remote success is not implied by local results.

## Remaining deficiencies by risk

**Critical before real onboarding or deployment**
- No staging deployment or proven supported Python Workers+D1 adapter. Database transactions, locks and auth semantics require actual tests on chosen backend. No licensed hosting or spend approved.
- No structured consent, evidence records, private storage, attachment validation or document access checks. Existing public JSON attributes accept arbitrary keys/strings and public descriptions could disclose sensitive content. No public disclosure review workflow or evidence-backed claim verification.
- No MFA or rate limiting, separate issuer/verifier roles, restrictions for data-entry or organization admins, secure initial activation, or perimeter controls; broad Django change permission still authorizes issuance. No backup/restore procedure or live cutover plan.
- No event, material/package batch specialization, category definitions, provenance ancestry cycle detection, robust locking for cross-record graph constraints or version history. Existing normal save validations can be bypassed by bulk SQL/ORM update; not a substitute for database constraints and service-level invariants.
- Existing issued IDs must be mapped from D1 before migration; no data reconciliation or imported identifiers tested. No production database credentials or data used.

**Functional completion**
- Public graph filters published passports/relations and basic person consent; structured entity and relation visibility, cascade consent, all routes and search pagination remain.
- Admin is baseline CRUD/actions rather than custom overview and guided wizard. No admin dashboard or data export.
- Only SVG generation with first-party origin; independent QR decode, label dimensions, PDF/PNG/ZIP and staging URL tests not implemented.
- Missing complete public directories, canonical metadata, sitemap, robots, accessibility tests, methodology and terms, contact links. Existing pricing is introductory and disabled; no payment collection, business accounts or usage limits.
- Docker runs as nonroot; release steps, image scans, storage/backups and actual deploy validation still required. No CI deployment steps.
