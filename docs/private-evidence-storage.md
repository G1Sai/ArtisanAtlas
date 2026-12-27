# Private evidence storage (MVP; disabled pending provider validation)

The new modular evidence endpoints do not expose a public file URL or use
general Django media/static storage. Staff MFA plus explicit permissions are
required before looking up an entity/document. Upload requires
`atlas.add_evidencedocument` and `atlas.view_entity`; download requires
`atlas.view_private_evidence`, `atlas.view_evidencedocument` and
`atlas.view_entity`. This is the current single-operator/single-tenant staff
model. Do not add business users/tenant roles without record-level access
controls and tenant-isolation tests.

## Integration (no new runtime dependencies)

1. Include `path("", include("atlas.evidence_urls"))` in the Atlas URLconf.
   Add `"atlas.evidence_middleware.EvidenceRequestMiddleware"` before CSRF
   middleware and any middleware that consumes request bodies. Configure the
   production proxy/WSGI server to enforce a maximum evidence request body of
   5 MiB + 64 KiB (5,308,416 bytes), connection/read timeout and upload rate
   limits. The middleware independently rejects missing, malformed and larger
   declared bodies before multipart parsing and applies private headers.
2. Add staff-only links to `reverse("evidence_upload", args=[entity.pk])` and
   `reverse("evidence_download", args=[document.pk])` in the relevant
   authorised admin screens. Leave EvidenceDocument metadata read-only;
   `approved_public` must not make private files publicly downloadable.
   No schema changes or new third-party dependencies are needed.
3. Keep these Django settings false unless separately enabled:
   `ATLAS_EVIDENCE_ENABLED`, `ATLAS_EVIDENCE_ALLOW_LOCAL`,
   `ATLAS_EVIDENCE_PDF_ENABLED`, `ATLAS_EVIDENCE_PRIVATE_BACKEND_VERIFIED`.
   Application settings can read explicit, managed environment flags. Do not
   infer these flags from the existence of credentials or a staging hostname.

For development or tests only, set DEBUG true, ATLAS_STAGING false,
ATLAS_EVIDENCE_ENABLED and ATLAS_EVIDENCE_ALLOW_LOCAL true, and provide an
absolute ATLAS_EVIDENCE_LOCAL_ROOT outside the source tree, media and static
roots. The path must resolve to itself (not a symlink) and be owned by the
current user with permissions no broader than 0700. Object files are 0600.
No filesystem storage is allowed in staging or production, even with the
feature enabled. Django's in-memory backend is also forbidden there.

For hosted storage, configure a separate `STORAGES["evidence"]` backend
implementing Django's Storage interface; never alias public/default storage.
Only enable after the chosen provider has been approved, configuration and
credentials have been verified, and durable private object storage, access
scoping, encryption at rest, TLS and restore have been tested. The application
does not generate a backend URL or signed URL. S3-compatible systems such as
R2 can use a separately installed, pinned/audited, tested Django storage
provider, but no provider package or live bucket is provisioned here. No
unverified package/version or chargeable provider is selected by this change.
If any backend is missing or unverified, enabled endpoints return 503.

## Security and data handling

- New uploads accept at most 5 MiB of UTF-8 plain text. HTML, XML, unsupported
  control characters and binary or image formats are not accepted. Content
  is inspected independently of user-supplied name and MIME; filename is
  normalised to an ASCII attachment name and never used as the object key.
- Optional PDF support is disabled unless explicitly enabled. This constrained
  acceptance gate checks the header, exactly one EOF, classic cross-reference
  table and object offsets/catalog, and rejects active PDF names (including
  escaped names), forms, encryption, attachments, incremental/object-stream
  PDFs and risky features. It does not render or decompress untrusted PDFs.
  It is intentionally not a general PDF parser or malware scanner, and does
  not guarantee safety when a person opens an attachment. Keep hosted PDF
  support disabled until the upload policy and malware/endpoint controls are
  reviewed. Images remain deferred; no Pillow or image-decoding dependency.
- File keys are random opaque UUID-based names under private/evidence/v1/.
  The object is written and read back for length plus SHA-256 verification
  before the database metadata and actor audit transaction commits. A failed
  known database operation compensates by removing the unreferenced object.
  Database/object storage are not a distributed transaction: uncertain SQL
  outcomes retain the private object, without serving it unless verified
  metadata exists. Never garbage collect objects blindly; reconcile private
  storage keys against a backup-consistent database snapshot and retain
  orphaned/uncertain objects under an approved recovery policy.
- Downloads require verified MFA and private-read permission on every request.
  Size limits and SHA-256 are checked before any bytes are returned. Older
  metadata with non-conforming keys/digests, unavailable objects and tampering
  all fail closed. Delivery uses octet-stream attachment, nosniff, sandbox CSP,
  no-store, no-referrer and noindex. No inline PDF/image reader.
- Actor and document ID are recorded in append-only AuditLog successes.
  Provider errors are generic; no file contents, names, hashes, backend
  credentials/URLs or object keys are logged by these services. Restrict and
  redact staff access logs at the proxy as appropriate; request IDs can be
  sensitive even without file content.
- Real hosted provider permissions, outages, backup/restore, malicious upload
  scanning, retention/deletion and image metadata sanitisation remain
  deployment gates. Do not allow real verification files until those controls
  and operator access have been verified.

## Verification

The 11 isolated development tests use temporary private filesystem storage:
actual upload/download, SHA-256 and permissions, protected/unauthorised and
non-MFA paths, rejected malicious/oversize/multi-file input, optional static
PDF screening, CSRF and early body limits, non-public legacy metadata,
tamper/missing object failure, fail-closed configuration and rollback cleanup.
No live provider, private user records or credentials were used.
