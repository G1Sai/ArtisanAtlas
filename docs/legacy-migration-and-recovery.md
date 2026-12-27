# Legacy migration and recovery plan (not executed)

The existing production Worker and database are authoritative until an approved cutover. The Python application is being developed separately. Never run Django migrations or experiments against the existing D1 database. This document records a design for review, not a claim of successful legacy migration.

## Mapping and preservation

The D1 schema is defined in `migrations/0001_provenance.sql` and `migrations/0002_universal_provenance.sql`.

| Legacy record | Target concept |
|---|---|
| `villages` | VIL Entity + Location |
| `artisans` | ART Entity + ProducerProfile |
| `passports` and `product_details` | Product Entity + domain record + Passport; retain exact legacy public ID |
| `product_contributors` and original `passports.artisan_id` | One typed contributor relationship per normalized role; flag ambiguous duplicate roles for review |
| `suppliers` | SUP Entity + SupplierProfile |
| `materials` and `material_batches` | MAT/MBT entities and typed domain records |
| `product_materials` | One `contains` edge per normalized role with decimal quantity and unit |
| `provenance_events` | Event metadata; do not infer input/output batches, quantities or exact origin absent evidence |

Keep an immutable crosswalk from each legacy table/key to its new UUID. Preserve every existing issued passport ID and URL (including `/passport/<ID>` and the canonical `/p/<ID>/` where applicable). Never recycle withdrawn IDs. Reject collisions, invalid IDs, unresolved foreign keys, unknown categories and ambiguous role links into a review queue, not silently into public data.

Legacy boolean consent and verification statuses do not prove structured consent, independent verification or exact physical sourcing. Retain historical values and original provenance as restricted migration metadata, mark records for manual review, and do not publish previously nonpublic records or elevate claims. Unknown, expired and withdrawn permissions must fail closed. Use exact decimal parsing for quantities and flag a quantity lacking a unit rather than guessing.

Treat `is_demo` as a demonstration flag, never a genuine verified record. Do not add fictional production statistics. Existing demonstration identifiers need a deliberately labelled compatibility route or a documented decision to retire the demo; do not turn them into a verified real product.

## Rehearsal and cutover gates

- Use an isolated, founder-authorized export of production D1 schema and records. Preserve access restrictions, encrypt exports, never commit records, private evidence, credentials or database files. Do not inspect sensitive content unnecessarily.
- Run a dry-run importer into an empty staging PostgreSQL database from the export. Produce counts and validation errors without PII in logs; verify every ID, foreign key, unique key, relation, and status. Repeat import to prove idempotence. Validate representative legacy QR routes and public views with authorized synthetic or sanitized fixtures.
- Review ambiguities and consent evidence with the founder. Run an independent backup/restore drill into another isolated environment, then rerun checks and scans. Keep rollback path to existing Worker until signed off.
- A controlled freeze or validated delta capture is required before final export. Production database and DNS routing changes require explicit founder approval; confirm TLS, mail DNS and BIMI image route remain unaffected. Never alter existing mail records.

## Backup and recovery expectations

For conventional PostgreSQL, establish scheduled database-native encrypted backups and a separate tested restore location. Include schema, records, versions and evidence metadata. Export private object storage with access controls intact; verify checksums, inventory and record/object consistency, but do not include secret material. Backup retention, deletion and access policy require founder review and applicable privacy obligations.

For a rehearsal use an isolated database, e.g. a PostgreSQL custom-format dump written to a protected directory, restore to another fresh database with an appropriately scoped account, run Django checks and compare entity/passport/relationship/event counts plus representative integrity assertions; never drop or overwrite the source. Confirm revoked consent remains revoked after restore. Verify disaster recovery restores access controls as well as data and records recovery timing. Do not log passwords, database URLs or sensitive row contents.

Document actual recovery date, source version, application commit, restore duration, integrity checks and unresolved errors. This procedure is presently unexecuted; production recovery must not be claimed until demonstrated.

## Live route baseline (read-only)

On 27 December 2026, unauthenticated HTTPS reads of the existing site returned HTTP 200 for `/`, `/atlas`, and `/pricing`. `/bimi.svg` returned 404 (HTML). The validated `public/bimi.svg` is present on main, but the legacy Worker currently explicitly forwards only `/atlas.css` to the static asset binding. Preserve the SVG and ensure the new application serves it with the correct SVG media type; do not change production routing/DNS during development.
