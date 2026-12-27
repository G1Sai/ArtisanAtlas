# Security review and release gates

**Scope:** Django candidate at `c7f1b2c7f2fcba786462de7351bd5c1ef48ac306`, with a follow-up of baseline `6c380d4a62e708b917e75f046da5a2074bf48df7`. Tested only in a disposable local SQLite database using synthetic fixtures and Python 3.12.16; no production probing or database access. This is not a penetration-test certificate.

## Severity-ranked findings

| Severity | Evidence / source at original revision | Required resolution before exposing live administration |
|---|---|---|
| Critical | `atlas/services.py:7-24` accepted generic `change_passport`; a staff editor could directly issue, withdraw and republish an object (final HTTP 200, three audit rows). | Baseline now rejects re-publication of withdrawn passports. Still replace generic authorization with separately migrated review/issue/suspend/withdraw permissions, enforce state and consent at service level, verify actor and MFA, use transaction + row lock and audit. Withdrawal terminal; never recycle identifiers. |
| High | `atlas/admin.py:50-55`, `atlas/models.py:104-120`: staff having only generic `change_claim` POSTed the admin claim form to set independently verified/published, with no evidence; HTTP 302, persisted. | Remove privileged claim status/publish fields from generic ModelAdmin; reviewed state only through review service with evidence scope/method/reviewer/validity; distinct review permission, review audit and read-only historic records. |
| High | `config/settings.py:15-16`, `atlas/views.py:44-47`: 12 invalid admin password POSTs returned normal HTTP 200; valid password alone logged in. QR is separately staff/model-permission gated but no OTP. | Mandatory MFA for the admin and each custom operational endpoint, durable password throttle, TOTP retry throttle/replay protection, short session expiry and user/device lifecycle. The local OTP/Axes smoke tests below show an integration path, not a deployment. |
| High | `atlas/models.py:33-50`, `atlas/admin.py:8-14`, `atlas/views.py:14-15,35-41`: one editable consent boolean governs only artisan/farmer; all text/JSON fields/claim text are published together. | Scoped structured consent records; maintain expiry/withdrawal history, block publication without valid grants, explicit allowlisted public projections for attributes, descriptions and links; no generic consent edits. Avoid name duplication inside other records after withdrawal. Both endpoints and published relationship must be visible. |
| High (feature absent) | No evidence file model/storage/access endpoint existed. | Keep private evidence objects in restricted storage; no public media URL or direct bucket credentials; authorized retrieval per object and purpose, scan/validate actual MIME/file bytes and max size, reject active SVG/HTML and path traversal, random object keys, strip unnecessary image metadata. Test unauthenticated/unprivileged/cross-scope downloads; do not claim private storage works before implementation. |
| High | `atlas/admin.py:43-55`: relationship/claim admin directly edits published fields and can grant change permissions separately from issuance. | Generic roles edit drafts only; separate publication approval, prohibit editing published records outside a versioned workflow, no deletes/audit edits; protect direct POST even when controls are hidden. Restrict user/group permissions to individually authorized superadmins. |
| High (operations absent) | No encrypted database/object backup policy, recovery drill, storage inventory or secure superuser activation. | Restore new staging database from encrypted backup, verify FKs and counts, restore private evidence with access checks, document recovery point and recovery time targets. Do not create real data until actual persistence/restore tests pass. |
| Medium | Original `config/settings.py:5-14,20-25,33-40` accepted a one-character production key, default localhost hosts, non-first-party HTTPS origin; no explicit session duration. | Baseline rejects weak keys and missing host allowlist, validates HTTPS origin and TLS DB, adds secure session settings. Independently insist QR origin is specifically https://artisanatlas.in even if staged on unrelated hostname; use verified immutable trusted-proxy settings, not client-supplied forwarding headers. |
| Medium | Original `atlas/views.py:19-43`: published passport sets no-store but directory and withdrawn page omitted cache controls. | Baseline adds never-cache to database-backed directory/passport/withdrawn views. Verify all new directory/JSON/API routes and CDN bypass, including error/withdrawal surfaces, especially when temporary data contains personal information. |
| Medium | `atlas/models.py:62-70`: Passport.save checks public ID/entity immutability, but QuerySet.update/bulk SQL can bypass it; identity deletion prohibited in admin only. | Application services, permissions, immutable DB-level semantics where practical, explicit migration safeguards. Test backup/restore and concurrent issuance against chosen production database; no direct ad hoc SQL on live identifiers. |
| Medium (deployment-dependent) | Gunicorn access logs; proxy/header settings not yet exercised under deployed reverse proxy. No Content Security Policy policy in baseline. | No password, OTP, cookie, token, private evidence path, identifiers of private records, or sensitive query strings in logs; restrict access/retention. Add compatible CSP, check security headers HTTPS remotely, restrict admin route perimeter with Cloudflare Access where authorized. Verify proxy strips untrusted forwarding headers; no production HSTS preload until founder approves and all subdomains are verified. |

The original code's ordinary Django controls **passed** local checks: anonymous/not-staff admin and QR 302, staff without `atlas.view_passport` QR 403, disabled user password authentication false, CSRF-missing admin POST 403, successful login rotated session key; a stored script test was escaped, SQL-style search matched no records, consent false removed a synthetic artisan's page (404), directory listing and reverse relationship. These are positive spot tests rather than proof against all XSS, injection, CSRF, IDOR or cache bugs. All five original tests passed after generating a disposable migration.

Production-like system check at original revision (synthetic config, no database connection) reported W005 and W021 for HSTS subdomains/preload; both are intentional opt-ins at baseline. Debug check is appropriately insecure and not deployable.

## Role policy

Use `atlas/security_policy.py` for backend model/action permission gates, with OTP verified on actual authenticated requests. It fails closed if the OTP middleware/device proof is absent. Model-level authorization is not object-level scoping: enforce tenant/evidence/purpose/state/consent checks separately. The `configure_atlas_roles` command previews a strict matrix and **refuses to change group permissions** until every required permission exists and backend enforcement is explicitly confirmed using `ATLAS_ROLE_POLICY_ENFORCED`. Dry-run creates no users or groups. No default password or superadmin account is created.

| Role | Authorized | Deliberately not granted |
|---|---|---|
| Super administrator | Individually provisioned Django superuser for controlled setup, MFA mandatory | No everyday default shared credentials; do not grant this level to regular staff |
| Atlas Administrator | Operational draft CRUD, managed consent, read audit/issuance history | No auth user/group admin, no deletion; review and issuance require separately assigned roles |
| Data Entry | Create/update drafts and source references; evidence upload, not private evidence download | No publishing, independent verification, evidence review, consent withdrawal, auth management |
| Verification Officer | Claim and passport review, controlled private-evidence access within authorized scope | No issuance, withdrawal, auth management |
| Passport Issuer | Issue/withdraw/suspend after valid review, view version/issuance history | No claim verification, private evidence access, generic draft updates |
| Auditor | Read permitted records and audit history | No private evidence by default, no mutations |
| Future business administrator | Not enabled | Tenant and organisation separation must be implemented and tested first |

Implement custom permissions on relevant models, including `review_passport`, `issue_passport`, `suspend_passport`, `withdraw_passport`, `review_claim`, `manage_consent`, `view_private_evidence`. Add object checks and enforce protected fields for draft-only roles. ModelAdmin and services must both enforce them (e.g. pass request.user through `require_staff_permission(user, "atlas.issue_passport")`). Don't rely on generic `change_*` for a transition or generic `view_evidencedocument` for private bytes. Separate approval/issuance actors where specified. Review the eventual group matrix with actual model names and migrated permissions; never silence a missing-permission failure.

## MFA and password rate limit

Official references: [django-otp auth integration](https://django-otp-official.readthedocs.io/en/stable/auth.html), [django-axes usage](https://django-axes.readthedocs.io/en/stable/3_usage.html), [configuration](https://django-axes.readthedocs.io/en/stable/4_configuration.html), [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/).

A tested conventional Django candidate profile used `django-otp==1.8.1`, `django-axes==9.1.1`, the new OTP admin site and these settings (add to real deployment configuration, test/vulnerability-audit pins first):

```python
from datetime import timedelta
# Replace django.contrib.admin entry, preserve app label "admin":
INSTALLED_APPS = [
    "atlas.security_apps.AtlasAdminConfig" if app == "django.contrib.admin" else app
    for app in INSTALLED_APPS
] + ["django_otp", "django_otp.plugins.otp_totp", "django_otp.plugins.otp_static", "axes"]
# Place immediately after AuthenticationMiddleware:
# "django_otp.middleware.OTPMiddleware"
# Place at end of MIDDLEWARE:
# "axes.middleware.AxesMiddleware"
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]
AXES_HANDLER = "axes.handlers.database.AxesDatabaseHandler"
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_SENSITIVE_PARAMETERS = ["password", "otp_token", "otp_device"]
```

Run dependency audits and commit pins; migrate OTP and Axes app migrations. Verified under a **separate local test-settings profile**: actual admin POST with password but no OTP was denied, password plus generated TOTP permitted admin (302 then 200), a password-only session could not access admin, actual repeated password attempts returned 429 and continued blocking a correct password+TOTP until cooldown. All three MFA tests passed. These tests must also pass in the real production-like settings and staging environment; the default profile intentionally flags them as skipped until OTP/Axes are configured. That is **not** a pass for deployment. Apply OTP proof to QR exports and private evidence endpoints, not just the AdminSite. Test OTP replay and repeated invalid OTP tokens, account disable/reset etc. Use database-based Axes handler, not per-process cache. Verify trusted client IP at the real proxy and add upstream controls for distributed attacks and resource exhaustion; avoid relying on spoofable forwarding headers.

Existing baseline unit tests that call `Client.login` (rather than posting actual login with a request) will need an explicit unit-test isolation of Axes or a real auth test path. Tests using `force_login` must not be considered proof of MFA authorization. Separate service tests may mock an already-verified request user; integration tests must obtain actual verified session.

## Secure founder activation and operations

- Provision a specific named admin with a protected, interactive or first-party one-time account activation process on isolated staging; no public repository, shell logs, ordinary chat or email of plaintext passwords or TOTP secrets. Founder sets password and enrolls smartphone authenticator through an authenticated, expiring HTTPS enrollment process. No default password. Until enrollment and recovery are proven, administrative production access remains closed.
- Offer hashed single-use emergency recovery codes with secure owner-only handling, device rotation/revocation and fresh MFA for account/role changes. Document a recoverable, audited break-glass procedure.
- Store managed secret and database/object credentials only in authorized host secret store. Use least-privilege database role, HTTPS, secure cookies, scoped trusted proxy, security headers, backup/restore drill and actual vulnerability checks.
- Require release tests for direct unauthorized access, role/field escalation, withdrawal/state, expiry/consent, private fetch/upload, malicious inputs, real PostgreSQL transaction races, auth/OTP/rate limits, backup restore, HTTPS routes and deployed QR resolution. No claim of production security until these have executed successfully.

