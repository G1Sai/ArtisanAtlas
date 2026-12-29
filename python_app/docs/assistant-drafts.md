# Assistant draft gateway (v1)

A no-cost, narrow integration for the founder's assistant. It is not an AI
model, public chatbot, human admin login, or substitute for the founder's
publication/verification workflow. The assistant can retrieve the non-sensitive
active category/type catalogue, create private drafts, and change its **own**
still-private draft's name, description and category. It cannot publish,
withdraw, approve, fabricate consent or verification, upload evidence, access
unrelated records, manage users, or change a draft after human review or
publication permission is enabled.

## Founder-controlled enrollment

After deployment, the assistant runs the client init command on its own private
machine, using a new owner-only key file *outside* the repository:

```sh
python scripts/assistant_draft_client.py init --key /private/path/atlas-assistant.ed25519
```

The command outputs only a 64-character hexadecimal Ed25519 **public** key.
The founder signs into the existing OTP-protected admin, opens
**Atlas → Assistant draft access → Add**, enters a label, pastes the public key,
explicitly enables access, and saves. Share the credential UUID shown in the
list with the assistant. It is an identifier, not a secret. Do not share a
password, TOTP, bootstrap token, private key, or admin session. A dedicated
inactive audit actor is created with an unusable password and no staff
privileges. The admin is accessible only to MFA-verified superusers.

The founder can revoke access at any time by unchecking Enabled and saving.
Revocation serializes with in-flight mutations. For a compromise, revoke first,
then enroll a new key. A new credential does not inherit ownership of older
drafts. Existing drafts remain available for the founder to complete and review.

## Sending signed operations

```sh
python scripts/assistant_draft_client.py request \
  --key /private/path/atlas-assistant.ed25519 \
  --origin https://your-assigned-host.up.railway.app \
  --credential YOUR-ENROLLED-UUID < request.json
```

Use `--envelope` if the hosting gateway drops custom authentication headers. This carries the same exact signed bytes in base64 inside a bounded JSON object; the permissions and signature checks are unchanged. A valid signature can receive a minimal inactive-credential or invalid-audit-principal error, but never catalogue or draft data without active authorization.

Payload examples are synthetic; do not populate fictional production records.
For real records, ask the founder for the actual facts, category, relevant
context, and consent-grounded publication choices. Only the founder approves
publication/verification/consent in the existing guided workflow.

```json
{"operation":"catalog"}
```

```json
{
  "operation":"create",
  "request_id":"11111111-2222-4333-8444-555555555555",
  "kind":"PRD",
  "category":"pottery",
  "name":"Example private draft",
  "description":"Illustrative only; not a real record."
}
```

Use a new client-generated UUID per intent. Keep the UUID and exact request
body unchanged for a retry; the server returns the original receipt. A
different body with the same request ID is rejected. The response includes
draft UUID, passport identifier, update timestamp, and the founder's guided
completion admin path. The passport remains invisible to public discovery.

To update, use operation `update` with a **new** request ID, the returned
`draft_id`, the exact prior `updated_at` as `expected_updated_at`, and the three
full editable fields (`name`, `description`, `category`). Type/identifier and
ownership cannot change. An out-of-date timestamp or record already reviewed,
published, or publication-enabled triggers a conflict; pass the human task back
to the founder rather than overwrite. A retry of a committed operation returns
the original receipt even after later state changes; that receipt is historical.

## Security and limitations

The HTTPS-only exact-path gateway accepts a short-lived Ed25519 signature over
the method, exact hosting origin + route, credential UUID, timestamp, and SHA-256
body digest. It rejects ambient cookies, unsigned/tampered requests, expired
timestamps, disabled credentials, extra fields, unsupported operations and
oversized bodies. It bypasses browser CSRF middleware **only on this signed
non-cookie endpoint**; browser CSRF, admin MFA and publication checks are
unchanged. It runs only on the assigned hosting hostname and requires actual
database row locks (PostgreSQL), not SQLite. The public Cloudflare edge must
continue rejecting the `/staff/` route.

Mutations are serialized per credential, limited in volume, idempotent, and
transactional with audit logs. Operation history stores a body hash and receipt,
not request content or signatures. No private key or password goes in the
repository; the founder supplies only the enrolled UUID and the assistant has
its own key. No assistant public-key enrollment or real passport creation is
required to verify deployment. Human review, typed domain records, linked
entities, category attributes, consent, supporting evidence and QR issuance
remain in the existing guarded admin. No unaudited arbitrary ORM access is
exposed.
