# Artisan Atlas Django development

Conventional Django 5.2 monolith. Work on `python-rebuild`; existing
Cloudflare Worker/D1 website on `main` remains untouched. See
[development tracker](../docs/development-tracker.md) and
[baseline audit](../docs/python-baseline-audit.md). Do not infer Cloudflare
Python Workers compatibility from the presence of Django source.

## Local development (Python 3.12)

From `python_app/`:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
export DJANGO_DEBUG=1
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --noinput
python manage.py collectstatic --noinput
python manage.py test
ruff check
pip-audit -r requirements.txt
python manage.py createsuperuser
python manage.py runserver
```

Use interactive `createsuperuser` for a local account; never commit or
reuse a password. On Windows PowerShell activate with
`.venv\\Scripts\\Activate.ps1` and use `$env:DJANGO_DEBUG="1"`.
Visit http://127.0.0.1:8000/admin/. Create local draft entities, consent
for people, draft passports, typed published relationships, then choose
the issue action from Passport admin. SVG QR generation requires staff
and passport viewing permission. No production readiness is implied.

The initial Django migration is committed. If models change, generate,
review and commit a new incremental migration. Do not generate migrations
in production; use checked-in migrations only.

## Conventional production configuration (not deployed)

Required: `DJANGO_DEBUG=0` (default), a strong managed `DJANGO_SECRET_KEY`,
explicit comma-separated `DJANGO_ALLOWED_HOSTS`, `PUBLIC_ORIGIN` with HTTPS
and an allowed hostname, `POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_USER`,
`POSTGRES_PASSWORD`. PostgreSQL TLS required; set `POSTGRES_SSLMODE=verify-full`
and configure trusted CA for production when available. No local SQLite in
production. `TRUST_PROXY_HTTPS=1` only when a trusted TLS proxy overwrites
the forwarded protocol header. Domain-wide HSTS policy opt-in
(`DJANGO_HSTS_SUBDOMAINS`, `DJANGO_HSTS_PRELOAD`) requires review, not silent activation.
Run `python manage.py check --deploy` and `python scripts/check_production.py`
with production-shaped configuration before staging, and `collectstatic`
as a release step. Initial deployment must not target the production D1 DB.

No staging environment, production data migration, TLS proxy, backup/restore,
MFA, private evidence storage, or real onboarding has been verified by these
baseline changes. See the tracker before deployment.
