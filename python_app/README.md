# Artisan Atlas Python MVP (development branch)
A conventional Django 5.2 application. Existing main-branch Workers site remains untouched. This version is NOT configured for Python Workers/D1: native PostgreSQL drivers, Django database and transaction semantics must be validated or adapted before a Workers deployment. A managed Python host or Cloudflare container is the conventional alternative; no paid hosting has been provisioned.

## Run locally
From python_app, with Python 3.12:
```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export DJANGO_DEBUG=1
python manage.py makemigrations atlas
python manage.py migrate
python manage.py createsuperuser
python manage.py test
python manage.py runserver
```
Windows PowerShell: activate with .venv\\Scripts\\Activate.ps1 and use $env:DJANGO_DEBUG="1".
Visit http://127.0.0.1:8000/admin/. Create entities, record consent for people, create a draft Passport for each, create typed published relationships, then use the Passport list action Issue selected passports. Download SVG QR through its admin link. Local QR URLs resolve to localhost; use a reachable staging origin for phone tests.

## Production preparation
Generate and commit initial migration after executing makemigrations; review it before deploying. Set DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS, PUBLIC_ORIGIN, POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD and configure TLS. Run migrate and collectstatic --noinput as release steps. Configure trusted proxy headers only behind a controlled proxy. Add MFA, rate limiting, backups, evidence storage and consent audit history before real data onboarding. Do not connect or overwrite existing D1. Export and map legacy records and identifiers before cutover; preserve BIMI asset and legacy routes. No production deploy or migration executed.

## Scope
Admin CRUD, issue/withdraw, public passport lookup, typed bidirectional links, public claim labels, SVG QR, existing commercial terms. Not implemented: document upload, consent evidence history, true verification workflows, category schema editor, production transformation events, customer tenancy, payments, batch QR export, automated legacy migration. No sample real records.
