# D1 activation

The production Worker configuration remains unchanged until a real D1 database ID is available. Run from the repository root with an authenticated Wrangler session:

```sh
npx wrangler d1 create artisan-atlas-db
```

Add the returned database ID to the existing wrangler.jsonc, preserving its existing keys:

```json
"d1_databases": [
  {
    "binding": "DB",
    "database_name": "artisan-atlas-db",
    "database_id": "REPLACE_WITH_REAL_DATABASE_ID"
  }
]
```

Do not deploy the placeholder. Apply and inspect the migration locally before applying it remotely:

```sh
npx wrangler d1 migrations apply artisan-atlas-db --local
npx wrangler d1 migrations apply artisan-atlas-db --remote
```

## Passport API contract (planned, not implemented)

- GET /api/passports/{id}: query public_passports with a bound SQL parameter; return 404 for unpublished or consent-blocked records.
- Public product QR codes should link to a stable first-party passport URL, not a third-party tracking service.
- Generate opaque IDs with cryptographically secure randomness; retain AA-DEMO-001 only as an explicitly labelled demo.
- Never expose provenance_events directly. Apply passport publication and consent checks, and review event descriptions for private information before publication.
- No unauthenticated writes. Administrative authentication and evidence review must precede real product onboarding.
- Verification must be evidence-based; GI registration is not proof that a particular product is authentic.
- Consent must be recorded through a restricted workflow before identifying an artisan. Keep private evidence outside public responses.

## Acceptance checks

Verify migrations locally, test draft and withdrawn records, revoked consent, invalid IDs, demo status and public response fields before enabling production reads. Confirm deployment and HTTPS separately.
