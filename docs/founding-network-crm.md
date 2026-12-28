# Founding Network institutional CRM

A dedicated Django app, `founding_network`, shares the existing private
PostgreSQL and MFA-protected Django admin. It creates no public URL, API,
outreach worker, email sender, billing, data export job or new service.
The migration is schema-only: no prospect data, credentials or synthetic
prospects are inserted into the application database. Tests use .invalid
domains and synthetic records in test databases only.

## Integration and access

Add `founding_network.apps.FoundingNetworkConfig` to INSTALLED_APPS and
run reviewed migrations. Existing admin autodiscovery exposes the models
only in the existing staff admin. Existing role provisioning does **not**
grant CRM permissions. Explicitly assign a selected MFA-enrolled, active
staff member the required permissions under the founding_network app
label. No nonstaff or ordinary Atlas data entry roles gain access.
Superusers have all model permissions by Django design and remain MFA-gated.

- Prospect: view/add/change, separate import_prospect and export_prospect.
- Campaign: view/add/change. Its active flag is planning metadata, not sending.
- ContactHistory: view/add, append-only admin; related choices also require view rights.
- Suppression: view/add plus manage_suppression, append-only admin.
- CRMEvent: view only. Internal create/change/import/export records identify actor.

This is a single-operator/single-tenant CRM, not a tenant isolation solution.
Grant permissions only to authorised institutional operations staff. Maintain
encrypted backups, database access, retention and least-privilege deployment.
Avoid exposing institutional/private data in public Git, web pages or log outputs.
No staff should collect confidential personal contacts or infer email addresses;
only documented official organisational addresses and publicly listed professional
decision-makers. Contact/source claims still require human review.

## CSV

The private prospect list includes a permission-checked import form with the
exact UTF-8 header. Imports are bounded to 2 MiB / 2,000 rows, validate rows
before commit, roll back invalid batches, and skip canonical institution
name/location duplicates without overwriting existing records. Imported
prospects start in research state and are assigned to the authenticated importing
operator; supplied status/owner columns are ignored. Normalisation detects
case and whitespace variants, not every alias/spelling variant; research review
is still necessary. Explicit outbound contact is never initiated by CSV.
CRMImportMiddleware is enabled ahead of CSRF and rejects missing or ambiguous lengths, non-multipart POSTs and body lengths above 2 MiB + 16 KiB (2,113,536 bytes) before reading multipart data. Configure the same upstream request-body limits and ambiguous framing rejection before enabling production uploads; the provider must enforce actual socket transport bounds.

The admin export action is POST/CSRF-protected by Django admin and requires
explicit export permission; it is capped to 2,000 rows and uses formula
escaping for potentially executable spreadsheet cells plus private no-store
headers. Keep exports in approved private storage; CSV escaping is not a
substitute for controlled spreadsheet openings and recipient verification.

## Suppression and contact history

Institution suppression sets do-not-contact status. Channel suppression
normalises institutional email or phone and rejects subsequent outgoing
contact record creation on that channel (including shared addresses across
prospects). No application feature sends outreach. Any future sending workflow
must consult suppression at send time; this module does not authorise it.
Only add contact records for actual interactions, not plans. Corrections and
suppression are recorded separately; admin deletion/editing of contact/suppression
and audit records is disabled. Avoid bulk ORM updates/deletes, which bypass
application-level constraints and audit validation.

## Verification and limitations

Executed development system check, migration consistency check and tests
cover the private MFA admin entry points, no public route, required public
sources/date and estimate basis, normalized dedupe, atomic CSV import,
spreadsheet-safe export, permission restrictions, suppression and contact
history. Full PostgreSQL CI, upstream body limits, staging permission review
and access/backup controls still need release verification.

## Institutional IDs, source dates and office routes

The optional cluster field is distinct from district and category. Where
an official registration number is available, capture the identifier exactly
as published and its official source. A derived normalized registration key
ignores case, whitespace and separators; its database uniqueness constraint
and CSV duplicate lookup prevent alternate names or locations from counting
the same registered institution twice. If different independent institutions
appear to use the same normalized number (for example state-local numbering),
hold for manual review rather than inventing a registration value.

The source observation date (data_as_of) is nullable and independent of
verified_on, the date an operator reviewed source evidence. Both reject
future dates and the observation may not follow verification. Unknown dates
remain blank in export. Producer and passport estimates are nullable,
require explicit evidence and basis, and must not be treated as verified
current producer counts. An unknown estimate is not zero; aggregate counts
must be labelled as estimates and missing values excluded.

An institution has one prospect and can retain additional public offices,
forms, email and telephone channels as alternative_contact_routes notes,
with contact qualification notes and an official public source/verification
date. Record each route's actual official source/date and limitations in
those notes. These are not independent prospect rows and no automatic
contact action processes them. Channel suppression applies to structured
primary addresses; any future operational use of alternative routes
requires a structured child-route model and suppression check per route.

The private changelist dashboard uses actual ORM counts of institutions, source-verified records, qualified and later stages, meetings and partners, and current suppression. Outbound and inbound counts reflect only recorded historical interactions; missing interaction history is labelled Not recorded. Contact-history and suppression aggregates require the specific corresponding view permissions; no contact or suppression data is exposed to ordinary prospect viewers.
