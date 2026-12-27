# Free-stage deployment runbook

This is for a separate owner-authorized Render Free service and Neon Free PostgreSQL project only. No production domain, main branch, existing Cloudflare Worker/D1, DNS, email or billing changes. Never load real passports or private evidence into staging.

1. Wait for all CI checks on the exact deployment commit. Create or select a founder-owned free Neon project/database dedicated to staging; confirm quota, no card/charge and record the project identity without credentials.
2. Connect Render to only the ArtisanAtlas repository (or public repository URL where possible), choose branch `python-rebuild`, root `python_app`, explicitly select Free, no disks and auto-deploy off. The repository's `render.yaml` specifies one free web service only.
3. Set the secret environment variables in the hosting dashboard, not Git or chat. Django secret key is generated; supply the isolated Neon project's TLS PostgreSQL connection URI as one managed `DATABASE_URL` secret; never paste this into chat, source or logs. The alternative split POSTGRES_HOST/DB/USER/PASSWORD settings remain supported, but never set both. Use TLS, assigned `onrender.com` hostname and no custom domain; production settings are enforced. Render's staging start command applies **committed** migrations, then starts a single Gunicorn worker. No dynamic migration generation. For production use a separate controlled release procedure.
4. Verify HTTPS home/paging, SVG BIMI bytes, static assets, no indexing, low resource footprint and the auth redirect. Activate a named admin securely (no default password), enroll an owner-controlled TOTP device, test login, role permissions, record creation and review, issuance, QR export and public resolution; use synthetic records. Secure bootstrap needs a first-party management task or encrypted one-time owner activation; do not publish or log credentials/TOTP seeds. No sample credential in repository.
5. Confirm PostgreSQL rollback, duplicate issuance prevention, private evidence prohibition until trusted storage, scope-based consent, withdrawal, backup/recovery. Preserve all existing real production ID routes. Verify cold-start responsiveness before any production routing decision.
6. Production QR exports encode `https://artisanatlas.in/p/<ID>/`. For staging scan tests decode the final QR and exercise the same path on the staging hostname; clearly explain live DNS/product ID resolution remains unverified until the production cutover. No production record created by a stage scan.

Render Free does not provide a paid pre-deploy command; the isolated one-instance stage applies existing migrations before serving. Never use this as authorization to migrate the existing D1 database. Render's [Blueprint reference](https://render.com/docs/blueprint-spec) specifies free plan, rootDir, autoDeployTrigger and environment configuration; review plan and billing screen before provisioning. A local passing test run is not a live deployment.

**Current state:** staging provider sign-in and credentials required. CI and actual hosted deployment must be verified before production-ready claim. Free cold-start reliability limitations remain as described in ADR-0001.

## Secure first founder account (only on isolated staging)

The application has an optional one-time HTTPS activation route, disabled by default. After CI passes and the fresh PostgreSQL stage is confirmed, temporarily configure managed `ATLAS_BOOTSTRAP_ENABLED=1` and an independently generated, 43–128 character URL-safe setup token with at least 256 bits of entropy. The owner should generate and keep the token privately in their password manager/secret store, or use a secure hosting-dashboard-generated secret. Do not put the token in Git, a URL, email, ordinary chat, or logs. This is an activation secret, not the founder's password.

The founder opens `/admin-setup/` on the verified HTTPS staging hostname, enters the token, chooses their own username, email and strong password, enrolls the server-generated TOTP key in their authenticator and enters a fresh six-digit code. No user exists until TOTP confirmation succeeds. The owner then signs in at `/admin/` with password plus a new TOTP code. The activation endpoint closes when any superuser exists; immediately remove the setup token and disable activation in the hosting dashboard. Establish an owner-only audited recovery procedure and backup before real use. The route fails closed on SQLite or insecure transport. Rehearse this with synthetic credentials only in CI/staging; never use a default password.


Role setup: local execution of `configure_atlas_roles --apply` succeeded against an isolated database, creating/reconciling the five operational groups without assigning any user or creating credentials. The staging service applies the reviewed role matrix after committed migrations. The founder assigns individuals to the minimum required group(s); no future business role until tenant isolation is tested.

The Blueprint's `ATLAS_STAGING_SECRET_SEED` uses Render's generated 256-bit base64 value; Django derives a domain-separated high-entropy signing key. The exact staging configuration was tested with a synthetic seed and passed production-settings validation; no real secret was committed.

## Card-free Railway fallback

Render's $0 instance creation opened a required temporary $1 card authorization. Do not add payment details without specific approval. The isolated free Neon Singapore project was created successfully (project `artisan-atlas-staging`; one database, no object storage activated). Never reuse real production data.

Railway's documented Free plan has $5 monthly usage, no credit card, and sleeping services; new accounts have a time-limited free trial first. It is suitable for a controlled stage, not a guarantee of reliable always-on public service. Check actual plan/usage before provisioning, enable Serverless and one replica, and never upgrade or attach chargeable resources. Prefer Singapore beside Neon, connect only `G1Sai/ArtisanAtlas` with founder-approved scoped GitHub app permissions, and deploy only `python-rebuild`.

Create an empty service, configure root directory `/python_app`, generate a Railway public staging domain (not a custom domain), set `ATLAS_STAGING=1`, `DJANGO_DEBUG=0`, `TRUST_PROXY_HTTPS=1`, `ATLAS_ROLE_POLICY_ENFORCED=1`, an independently managed `ATLAS_STAGING_SECRET_SEED` and TLS `DATABASE_URL` in private host variables. The app uses the assigned `RAILWAY_PUBLIC_DOMAIN` ending in `.up.railway.app` (or assigned Render hostname ending in `.onrender.com`); other hosts are rejected. Start command:

```sh
sh -c "python manage.py collectstatic --noinput && python manage.py migrate --noinput && python manage.py configure_atlas_roles --apply && exec gunicorn config.wsgi:application --bind 0.0.0.0:\$PORT --workers 1 --threads 2 --timeout 60"
```

Use an isolated service; do not add a Railway database or volume when using Neon. Do not log or copy secret values into this file. Verify outbound PostgreSQL access and actual runtime behavior before claiming hosted deployment. [Railway free plan](https://docs.railway.com/pricing/free-plan), [monorepo settings](https://docs.railway.com/deployments/monorepo), [serverless](https://docs.railway.com/deployments/serverless).
