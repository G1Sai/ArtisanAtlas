# Provenance domain (development branch)

The initial migration stays intact. Migrations 0002 and 0003 add a typed registry,
category definitions and values, specialised records, event provenance, scoped
consent, evidence metadata, review records, issuance/version history and
permissions. Migration 0003 creates eight editable category definitions and
optional starter attributes; existing category slugs are mapped to FK records.
It does not invent producer, batch, claim, consent or passport data.

## Relationship and batch storage

- Entity UUID and passport public ID identify the underlying record. Category
  slug remains a compatibility column; category_definition is the canonical FK.
- Relationship stores the directed edge once, with a reverse label for reverse
  navigation; roles identify distinct contributions. Use the existing
  product_batch, batch_of, contains, produced_by, supplied_by, located_in,
  processed_at and derived_from relationship types rather than duplicating links
  in specialised records. Batch records hold quantities and units, not redundant
  supplier/source/material foreign keys.
- EventInput and EventOutput store production links once. Explicit ancestry
  relationships and event input/output pairs participate in one cycle check.
  An event output identifies one newly generated batch; input allocation cannot
  exceed recorded quantity, using exact decimal quantities and matching units.
  Split and merge require balanced same-unit quantities; transformation allows
  changes/loss without inventing mass balance. TraceabilityBasis records recorded
  identity, mass-balance, estimated sourcing or unknown; none alone independently
  verifies physical origin. Draft allocations reserve quantity until removed.
- The ancestry singleton lock serialises graph and quantity mutations under
  PostgreSQL transactions. SQLite tests are development evidence, not proof of
  parallel transaction safety. Large graph checks currently scan existing edges
  and need scale/load testing. Normal model/admin saves use full_clean; do not
  use bulk_create(), QuerySet.update(), raw SQL or bulk deletes for provenance,
  consent, issuance or audit workflows: they bypass application validation.
- batch_ancestry(entity, reverse=False, recorded_only=True, public_only=False)
  gives direct upstream/downstream neighbours. The public-only mode requires
  published relationships or an explicitly published recorded event and
  publicly permitted endpoint relationship scopes. Internal event notes are
  never public output.

## Consent and issuance integration

Passport.objects.publicly_visible() only admits published, entity-permitted
passports and verifies structured active identity scope for artisans, farmers
and subjects with consent requirements/records. publicly_visible(scope)
additionally requires that scope. Relationship.objects.publicly_visible()
checks both endpoints and relationship publication. AttributeValue's public
query checks both visibility flags and scoped consent, including reference
visibility. Do not use the legacy Entity.consent flag as evidence of consent;
consent must be recorded from real documentation. Legacy JSON attributes are
not automatically safe for public display; use typed and approved attributes.

Use validate_required_attributes(entity) before publication. Issuance needs
transactional service orchestration and permissions; PassportVersion and
PassportIssuance provide immutable records, not a substitute for the lifecycle
service. Passport status and claim verification are separate. Private evidence
metadata does not itself store files or confer access: object storage,
content validation, authorised file retrieval and review workflow must be
integrated separately. The expanded schema alone is not production readiness.

## Executed model-layer evidence

Python 3.12.16, Django 5.2.20: system check passed; incremental migration
creation and full test-database migration succeeded; migration consistency
check passed; all 21 tests passed including 11 added domain tests (SQLite).
PostgreSQL concurrency, D1 compatibility and actual hosted deployment remain
unverified by this increment.
