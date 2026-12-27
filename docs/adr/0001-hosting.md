# ADR-0001: Hosting for the Django provenance application

**Date:** 2026-12-27  
**Status:** Proposed; deployment and acceptance evidence outstanding.  
**Scope:** Development branch `python-rebuild`. Existing production Worker, D1 database, DNS and website are unchanged.

## Decision

Retain conventional Django 5.2 and PostgreSQL as the target, with SQLite for isolated local development. Prefer a controlled, free conventional staging environment (Render Free + Neon Free), subject to account access, actual test results and quota verification. Do not migrate production or enable paid resources.

## Option A: Cloudflare Python Workers and D1

Cloudflare's official framework support for Django via WSGI and `django-cf` is encouraging, but the documented D1/DO Django adapter does not implement rollback: `transaction.atomic` is a no-op. The app at `c7f1b2c7f2fcba786462de7351bd5c1ef48ac306` already uses atomic transactions and row locks in passport transitions, followed by audit insertion. A failure midway can leave passport, issuance and audit state inconsistent if the existing transactional design is transplanted into that adapter.

D1's low-level batch operation can run SQL statements atomically, but using it would entail redesigning the service/ORM boundary, with explicit tests for failure and concurrency. Its documented ORM lookup/function limitations affect administration and date filtering. PostgreSQL drivers and asynchronous/thread execution also require compatibility testing inside Python Workers. Do not set unsafe async flags or reduce password-hashing hardness merely to achieve a deployment. Gunicorn and the conventional production configuration are not a drop-in Worker runtime.

| Required capability | Evidence / remaining gate |
|---|---|
| Django WSGI | Officially supported; this application has not been deployed there |
| ORM, migrations, FKs | django-cf and D1 support documented; app migration and integrity tests still required |
| Transactions | Documented hard mismatch for Django atomic rollback; do not use adapter unchanged |
| Authentication, admin, sessions | Not yet evidenced on Worker; ORM limitations and PBKDF2 CPU must be tested |
| Assets and QR formats | Asset binding documented; app static/QR libraries need runtime and memory tests |
| Private storage | R2 binding possible, but activation may enable usage-billed subscription; not authorized |
| CPU and memory | Workers Free: 10 ms CPU/request, 128 MB isolate; actual secure auth and QR load unmeasured |

Workers Free's daily 100,000 request limit and D1 limits of 5 million rows read/day, 100,000 rows written/day, 500 MB/database and 5 GB aggregate storage matter for availability. Staging and production can share account-wide quotas; avoid load experiments against production.

Sources: [Django](https://developers.cloudflare.com/workers/languages/python/packages/django/), [package compatibility](https://developers.cloudflare.com/workers/languages/python/packages/), [runtime restrictions](https://developers.cloudflare.com/workers/languages/python/stdlib/), [D1 batch API](https://developers.cloudflare.com/d1/worker-api/d1-database/), [foreign keys](https://developers.cloudflare.com/d1/sql-api/foreign-keys/), [D1 migrations](https://developers.cloudflare.com/d1/reference/migrations/), [Workers limits](https://developers.cloudflare.com/workers/platform/limits/), [D1 limits](https://developers.cloudflare.com/d1/platform/limits/), [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/).

## Option B: Conventional Django

| Option | Assessment |
|---|---|
| Render Free + Neon Free | Preferred for synthetic-data staging: conventional Python, managed persistent PostgreSQL, TLS/custom domain support, no recurring charge within documented quotas. Render sleeps after 15 minutes inactivity, cold starts approximately one minute, ephemeral local disk. |
| Render Free + Render Free PostgreSQL | Reject for persistent records: database expires after 30 days; no backups. |
| Koyeb Free + Neon Free | Alternative staging: free service sleeps after one hour; Koyeb free native DB active compute allowance only five hours/month. |
| PythonAnywhere Free | PostgreSQL and custom domains require paid plan. |
| Cloud Run + PostgreSQL | Billing account and usage beyond free quotas create charge risk. |

Neon Free currently documents 1 GB persistent PostgreSQL/project, 100 compute-unit hours and 5 GB public transfer/project/month, five-minute idle suspension, six-hour history and one manual snapshot, no scheduled snapshots. Quota exhaustion may suspend access. Free-stage availability is not guaranteed and cold starts are unsuitable for dependable QR scanning in production.

Neon Object Storage is an optional staging candidate: newly documented S3-compatible storage, 5 GB free/project, supported in Frankfurt and Singapore, private buckets and boto3-compatible access. Its transfer allowance is shared with PostgreSQL. Verify private access, credentials, image/public separation, durability and restore before using any real evidence.

Sources: [Render free](https://render.com/docs/free), [Django deployment](https://render.com/docs/deploy-django), [pricing](https://render.com/pricing), [Neon plans](https://neon.com/docs/introduction/plans), [Neon object storage](https://neon.com/docs/storage/overview), [Koyeb pricing](https://www.koyeb.com/docs/faqs/pricing), [PythonAnywhere features](https://help.pythonanywhere.com/pages/FreeAccountsFeatures), [Google Cloud billing](https://docs.cloud.google.com/docs/get-started/learn-about-billing).

## Option C: Paid alternatives (not approved)

An always-on Render web service starts at about USD 7/month plus managed PostgreSQL compute starting at USD 6/month, storage, taxes and usage. Cloudflare Containers require a Workers Paid subscription (USD 5/month minimum) and metered container resources. Example basic container (1 GiB memory, 4 GB disk, 0.25 vCPU) at 100 running hours and 2 consumed vCPU-hours/month is approximately USD 5.73/month including the base subscription, before database/storage/networking/observability/taxes. At 730 hours with sustained maximum CPU approximately USD 24.72/month before extras. These are modeled examples, not app measurements or quotes. No paid subscriptions or infrastructure without founder approval.

R2 has free allowances but Cloudflare documents an R2 subscription checkout and a primary payment method for purchases. Do not activate R2 without approval; do not assume free quota prevents charges.

Sources: [Containers pricing](https://developers.cloudflare.com/containers/platform/pricing/), [limits](https://developers.cloudflare.com/containers/platform/limits/), [R2 setup](https://developers.cloudflare.com/r2/get-started/), [R2 pricing](https://developers.cloudflare.com/r2/pricing/), [billing profile](https://developers.cloudflare.com/billing/get-started/create-billing-profile/).

## Staging acceptance gates

1. Passing CI and committed migrations. Use a fresh isolated staging app and managed PostgreSQL database; no production route/data.
2. Managed secret key, explicit staging hosts, TLS, secure cookies, database credentials and private-storage credentials. Never store secrets in Git or logs.
3. Apply reviewed migrations using a release job. Verify admin login/logout, disabled user, roles, CSRF, session expiration and rate limiting; secure founder activation without default credentials.
4. Create/administer records and issue passports; test stable IDs, concurrent duplicate issuance, rollback on deliberate audit-write failure, FK and uniqueness constraints, provenance event atomicity and quantity/ancestry validation.
5. Verify scoped consent and withdrawal, private evidence upload/retrieval authorization, file persistence across restart, backup restore to a separate isolated database.
6. Verify QR decode, staging record resolution and separately production-domain QR URL configuration; test static admin assets and BIMI, API/public routes, latency, memory and quota usage.
7. Prepare tested legacy ID/route migration and rollback plan; only after all gates pass and founder authorizes production cutover or expense.

If Workers testing is still desired, use narrowly scoped temporary staging permissions, separate Worker and separate D1 database; never the production Worker or database. A hello-world deployment is not sufficient.

**Actual validation:** Source inspection and current official documentation review. No credentials accessed, infrastructure provisioned, real staging deployment or production changes. The transaction incompatibility is documented, not measured in a deployment. The recommendation remains provisional until actual staging and application acceptance gates pass.
