import base64
import hashlib
import json
import time
import uuid
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .assistant_drafts import PATH, signature_message
from .models import (
    AssistantDraftAccess,
    AssistantDraftOperation,
    AssistantOwnedDraft,
    AuditLog,
    Claim,
    ConsentRecord,
    Entity,
    Passport,
)
from .test_helpers import verified_session


@override_settings(STAGING_HOST="testserver", ALLOWED_HOSTS=["testserver", "public.example"])
class AssistantDraftTests(TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.actor = get_user_model().objects.create_user("machine", is_active=False)
        self.credential = AssistantDraftAccess.objects.create(
            label="Test machine",
            public_key=self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex(),
            actor=self.actor,
            enabled=True,
        )
        self.client = Client(enforce_csrf_checks=True)
        self.lock_patch = patch("atlas.assistant_drafts.locking_supported", return_value=True)
        self.lock_patch.start()
        self.addCleanup(self.lock_patch.stop)

    def create_payload(self, **kwargs):
        return {
            "operation": "create",
            "request_id": str(uuid.uuid4()),
            "kind": "PRD",
            "name": "Synthetic private draft",
            "description": "No real records.",
            "category": "pottery",
            **kwargs,
        }

    def signed(self, payload, *, timestamp=None, sent_body=None, **headers):
        body = json.dumps(payload, separators=(",", ":")).encode()
        timestamp = str(int(time.time()) if timestamp is None else timestamp)
        message = signature_message(
            "testserver", str(self.credential.pk), timestamp, hashlib.sha256(body).hexdigest()
        )
        signed_headers = {
            "HTTP_X_ATLAS_ASSISTANT_KEY": str(self.credential.pk),
            "HTTP_X_ATLAS_ASSISTANT_TIME": timestamp,
            "HTTP_X_ATLAS_ASSISTANT_SIGNATURE": base64.b64encode(self.key.sign(message)).decode(),
            **headers,
        }
        return self.client.post(
            PATH,
            sent_body if sent_body is not None else body,
            content_type="application/json",
            secure=True,
            **signed_headers,
        )

    def test_unsigned_tampered_expired_revoked_cookie_and_wrong_host(self):
        payload = self.create_payload()
        self.assertEqual(
            self.client.post(PATH, "{}", content_type="application/json", secure=True).status_code,
            401,
        )
        self.assertEqual(self.signed(payload, sent_body=b'{"changed":true}').status_code, 401)
        self.assertEqual(self.signed(payload, timestamp=int(time.time()) - 121).status_code, 401)
        self.assertEqual(self.signed(payload, HTTP_COOKIE="sessionid=x").status_code, 400)
        self.assertEqual(self.signed(payload, HTTP_HOST="public.example").status_code, 404)
        self.client.cookies.clear()
        self.credential.enabled = False
        self.credential.save(update_fields=["enabled"])
        self.assertEqual(self.signed(payload).status_code, 401)
        self.assertEqual(AssistantOwnedDraft.objects.count(), 0)

    def test_signed_envelope_transport_and_diagnostic(self):
        body = b'{"operation":"catalog"}'
        now = str(int(time.time()))
        message = signature_message(
            "testserver", str(self.credential.pk), now, hashlib.sha256(body).hexdigest()
        )
        envelope = {
            "credential": str(self.credential.pk), "timestamp": now,
            "signature": base64.b64encode(self.key.sign(message)).decode(),
            "payload_b64": base64.b64encode(body).decode(),
        }
        def send(data, **headers):
            return self.client.post(PATH, json.dumps(data), content_type="application/json",
                                    secure=True, **headers)
        self.assertEqual(send(envelope).json()["scope"], "own_private_drafts_only")
        self.assertEqual(send({**envelope, "payload_b64": "e30="}).status_code, 401)
        self.assertEqual(send(envelope, HTTP_X_ATLAS_ASSISTANT_KEY=str(self.credential.pk)).status_code, 401)
        self.assertEqual(send(envelope, HTTP_COOKIE="sessionid=x").status_code, 400)
        self.client.cookies.clear()
        self.credential.enabled = False
        self.credential.save(update_fields=["enabled"])
        self.assertEqual(send(envelope).json(), {"error": "credential_disabled"})
        self.assertEqual(send({**envelope, "signature": "A" * 88}).json(),
                         {"error": "invalid_or_revoked_credential"})
        self.credential.enabled = True
        self.credential.save(update_fields=["enabled"])
        self.actor.is_active = True
        self.actor.save(update_fields=["is_active"])
        self.assertEqual(send(envelope).json(), {"error": "audit_principal_invalid"})
        self.assertFalse(AssistantOwnedDraft.objects.exists())

    def test_create_replay_and_no_publication_or_claims(self):
        payload = self.create_payload()
        first = self.signed(payload)
        self.assertEqual(first.status_code, 201, first.content)
        result = first.json()
        self.assertEqual(first.headers["Cache-Control"], "no-store, private")
        self.assertEqual(result["status"], "draft")
        self.assertFalse(result["publication_allowed"])
        self.assertEqual(self.signed(payload).json(), result)
        self.assertEqual(self.signed({**payload, "name": "changed"}).status_code, 409)
        entity = Entity.objects.get(pk=result["draft_id"])
        self.assertFalse(entity.publication_allowed)
        self.assertEqual(entity.passport.status, Passport.Status.DRAFT)
        self.assertFalse(Passport.objects.publicly_visible().exists())
        self.assertEqual(AssistantDraftOperation.objects.count(), 1)
        self.assertFalse(ConsentRecord.objects.exists())
        self.assertFalse(Claim.objects.exists())
        log = AuditLog.objects.get(action="assistant_draft_created")
        self.assertEqual(log.actor, self.actor)
        self.assertEqual(log.entity, entity)

    def test_update_own_draft_only_with_concurrency_and_review_guards(self):
        draft = self.signed(self.create_payload()).json()
        update = {
            "operation": "update",
            "request_id": str(uuid.uuid4()),
            "draft_id": draft["draft_id"],
            "expected_updated_at": draft["updated_at"],
            "name": "New name",
            "description": "New description",
            "category": "pottery",
        }
        other = Entity.objects.create(kind="ART", name="Not owned", publication_allowed=False)
        Passport.objects.create(entity=other)
        self.assertEqual(
            self.signed({**update, "draft_id": str(other.pk)}).status_code,
            404,
        )
        first = self.signed(update)
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(self.signed(update).json(), first.json())
        self.assertEqual(
            self.signed({**update, "request_id": str(uuid.uuid4())}).status_code,
            409,
        )
        entity = Entity.objects.get(pk=draft["draft_id"])
        self.assertEqual(entity.name, "New name")
        self.assertEqual(AuditLog.objects.filter(action="assistant_draft_updated").count(), 1)
        passport = entity.passport
        passport.status = Passport.Status.UNDER_REVIEW
        passport.save()
        self.assertEqual(
            self.signed(
                {
                    **update,
                    "request_id": str(uuid.uuid4()),
                    "expected_updated_at": first.json()["updated_at"],
                }
            ).status_code,
            409,
        )

    def test_unknown_operations_and_fields_are_rejected(self):
        for payload in (
            self.create_payload(publication_allowed=True),
            self.create_payload(consent=True),
            self.create_payload(category=None),
            self.create_payload(category="invented"),
            self.create_payload(category="bad\x00slug"),
            self.create_payload(name="bad\x00name"),
            self.create_payload(kind="BAD"),
            {"operation": "publish", "request_id": str(uuid.uuid4())},
        ):
            self.assertEqual(self.signed(payload).status_code, 400)
        self.assertFalse(AssistantOwnedDraft.objects.exists())
        catalog = self.signed({"operation": "catalog"}).json()
        self.assertEqual(catalog["scope"], "own_private_drafts_only")
        self.assertIn("pottery", [item["slug"] for item in catalog["categories"]])

    def test_rate_limit_bounds_new_mutations_but_allows_identical_retry(self):
        with patch("atlas.assistant_drafts.MAX_MUTATIONS_PER_MINUTE", 1):
            payload = self.create_payload()
            first = self.signed(payload)
            self.assertEqual(first.status_code, 201)
            self.assertEqual(self.signed(payload).status_code, 200)
            self.assertEqual(self.signed(self.create_payload()).status_code, 429)
            self.assertEqual(AssistantOwnedDraft.objects.count(), 1)

    def test_mfa_superuser_enrollment_and_revocation(self):
        user = get_user_model().objects.create_superuser("owner", password="fake-test-password")
        staff = get_user_model().objects.create_user("staff", is_staff=True)
        url = reverse("admin:atlas_assistantdraftaccess_add")
        browser = Client()
        browser.force_login(user)
        self.assertNotEqual(browser.get(url).status_code, 200)
        verified_session(browser, staff)
        self.assertEqual(browser.get(url).status_code, 403)
        verified_session(browser, user)
        self.assertEqual(browser.get(url).status_code, 200)
        public_key = (
            Ed25519PrivateKey.generate()
            .public_key()
            .public_bytes(Encoding.Raw, PublicFormat.Raw)
            .hex()
        )
        result = browser.post(
            url, {"label": "Assistant", "public_key": public_key, "enabled": "on", "_save": "Save"}
        )
        self.assertEqual(result.status_code, 302, result.content[:500])
        access = AssistantDraftAccess.objects.get(public_key=public_key)
        self.assertTrue(access.enabled)
        self.assertFalse(access.actor.is_active)
        self.assertFalse(access.actor.is_staff)
        self.assertFalse(access.actor.has_usable_password())
        self.assertTrue(
            AuditLog.objects.filter(action="assistant_access_changed", actor=user).exists()
        )
        change = reverse("admin:atlas_assistantdraftaccess_change", args=[access.pk])
        self.assertEqual(
            browser.post(change, {"label": "Assistant", "_save": "Save"}).status_code, 302
        )
        access.refresh_from_db()
        self.assertFalse(access.enabled)
