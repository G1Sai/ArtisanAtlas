"""Regression tests for the actual protected model-admin POST endpoints."""

from unittest import skipUnless

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    AttributeDefinition,
    AttributeValue,
    AuditLog,
    Category,
    Claim,
    ConsentRecord,
    Entity,
    EvidenceDocument,
    Kind,
    Passport,
    PassportIssuance,
    PassportVersion,
)

MFA_CONFIGURED = apps.is_installed("django_otp") and apps.is_installed("axes")


@skipUnless(MFA_CONFIGURED, "Admin workflow tests need the actual OTP-enabled admin profile")
@override_settings(SECURE_SSL_REDIRECT=False)
class ProtectedAdminWorkflowTests(TestCase):
    def setUp(self):
        self.category = Category.objects.get(slug=Category.WOOD)
        self.entity = Entity.objects.create(
            kind=Kind.PRODUCT, name="Test product", category_definition=self.category
        )
        self.passport = Passport.objects.create(entity=self.entity)
        self.user_model = get_user_model()

    def staff(self, name, codenames=()):
        user = self.user_model.objects.create_user(name, is_staff=True)
        user.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="atlas", codename__in=codenames)
        )
        return user

    def verified_client(self, user):
        # Login/MFA challenge itself is covered by test_security_mfa. These
        # tests exercise admin authorisation using a registered OTP session.
        from django_otp import DEVICE_ID_SESSION_KEY
        from django_otp.plugins.otp_totp.models import TOTPDevice

        device = TOTPDevice.objects.create(user=user, name="test", confirmed=True)
        client = Client()
        client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
        session = client.session
        session[DEVICE_ID_SESSION_KEY] = device.persistent_id
        session.save()
        return client

    def action(self, client, action, pk, model="passport"):
        return client.post(
            reverse(f"admin:atlas_{model}_changelist"),
            {"action": action, "_selected_action": str(pk), "index": 0},
        )

    def test_password_session_without_mfa_cannot_access_admin(self):
        user = self.staff("entry", ["view_entity", "change_entity"])
        self.client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
        response = self.client.get(reverse("admin:atlas_entity_change", args=[self.entity.pk]))
        self.assertEqual(response.status_code, 302)

    def test_generic_passport_editor_cannot_issue_or_direct_set_status(self):
        user = self.staff("entry", ["view_passport", "change_passport"])
        client = self.verified_client(user)
        self.action(client, "issue", self.passport.pk)
        self.passport.refresh_from_db()
        self.assertEqual(self.passport.status, Passport.Status.DRAFT)
        client.post(
            reverse("admin:atlas_passport_change", args=[self.passport.pk]),
            {"status": Passport.Status.PUBLISHED, "_save": "Save"},
        )
        self.passport.refresh_from_db()
        self.assertEqual(self.passport.status, Passport.Status.DRAFT)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_authorised_lifecycle_actions_and_immutable_withdrawal(self):
        reviewer = self.verified_client(
            self.staff("reviewer", ["view_passport", "review_passport"])
        )
        issuer = self.verified_client(
            self.staff(
                "issuer",
                ["view_passport", "issue_passport", "suspend_passport", "withdraw_passport"],
            )
        )
        permanent = self.passport.public_id
        # Cannot skip review, even as issuer.
        self.action(issuer, "issue", self.passport.pk)
        self.passport.refresh_from_db()
        self.assertEqual(self.passport.status, Passport.Status.DRAFT)
        self.action(reviewer, "submit_review", self.passport.pk)
        self.passport.refresh_from_db()
        self.assertEqual(self.passport.status, Passport.Status.UNDER_REVIEW)
        self.action(issuer, "issue", self.passport.pk)
        self.passport.refresh_from_db()
        self.assertEqual(self.passport.status, Passport.Status.PUBLISHED)
        self.action(issuer, "issue", self.passport.pk)
        self.assertEqual(PassportIssuance.objects.filter(passport=self.passport).count(), 1)
        self.action(issuer, "suspend", self.passport.pk)
        self.passport.refresh_from_db()
        self.assertEqual(self.passport.status, Passport.Status.SUSPENDED)
        self.action(reviewer, "submit_review", self.passport.pk)
        self.action(issuer, "issue", self.passport.pk)
        self.action(issuer, "withdraw", self.passport.pk)
        self.action(reviewer, "submit_review", self.passport.pk)
        self.action(issuer, "issue", self.passport.pk)
        self.passport.refresh_from_db()
        self.assertEqual(self.passport.status, Passport.Status.WITHDRAWN)
        self.assertEqual(self.passport.public_id, permanent)
        self.assertEqual(PassportVersion.objects.filter(passport=self.passport).count(), 6)
        self.assertEqual(AuditLog.objects.filter(passport=self.passport).count(), 6)

    def test_published_entity_and_typed_attribute_cannot_be_changed_by_draft_editor(self):
        Passport.objects.filter(pk=self.passport.pk).update(status=Passport.Status.PUBLISHED)
        user = self.staff(
            "entry", ["view_entity", "change_entity", "add_attributevalue", "view_attributevalue"]
        )
        client = self.verified_client(user)
        response = client.post(
            reverse("admin:atlas_entity_change", args=[self.entity.pk]),
            {"name": "Spoofed name", "description": "Changed", "_save": "Save"},
        )
        self.assertEqual(response.status_code, 403)
        self.entity.refresh_from_db()
        self.assertEqual(self.entity.name, "Test product")
        definition = AttributeDefinition.objects.filter(category=self.category).first()
        response = client.post(
            reverse("admin:atlas_attributevalue_add"),
            {
                "entity": self.entity.pk,
                "definition": definition.pk,
                "value": '"Typed value"',
                "public": "on",
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(AttributeValue.objects.filter(entity=self.entity).exists())

    def test_generic_claim_editor_cannot_set_verified_state_and_reviewer_can_record(self):
        claim = Claim.objects.create(
            entity=self.entity, text="Example claim", public_summary="Limited QA scope"
        )
        user = self.staff("entry", ["view_claim", "change_claim"])
        client = self.verified_client(user)
        review_url = reverse("admin:atlas_claim_review", args=[claim.pk])
        self.assertEqual(client.get(review_url).status_code, 403)
        client.post(
            reverse("admin:atlas_claim_change", args=[claim.pk]),
            {
                "text": claim.text,
                "public_summary": claim.public_summary,
                "status": Claim.Status.VERIFIED,
                "published": "on",
                "_save": "Save",
            },
        )
        claim.refresh_from_db()
        self.assertEqual(claim.status, Claim.Status.UNVERIFIED)
        self.assertFalse(claim.published)
        officer = self.staff("reviewer", ["view_claim", "review_claim", "view_private_evidence"])
        evidence = EvidenceDocument.objects.create(
            entity=self.entity,
            storage_key="qa/test.pdf",
            display_name="QA fixture",
            content_type="application/pdf",
            size_bytes=10,
            uploaded_by=officer,
        )
        client = self.verified_client(officer)
        self.assertEqual(client.get(review_url).status_code, 200)
        response = client.post(
            review_url,
            {
                "outcome": Claim.Status.REVIEWED,
                "evidence": evidence.pk,
                "method": "QA document review",
                "scope": "Fixture only",
                "limitations": "No certification",
                "valid_until": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        claim.refresh_from_db()
        self.assertEqual(claim.status, Claim.Status.REVIEWED)
        self.assertEqual(claim.reviews.get().reviewer_id, officer.pk)
        self.assertFalse(claim.published)

    def test_consent_actor_cannot_be_spoofed_and_withdrawal_logged(self):
        person = Entity.objects.create(kind=Kind.ARTISAN, name="Consent QA subject")
        operator = self.staff(
            "consent", ["view_consentrecord", "add_consentrecord", "manage_consent"]
        )
        client = self.verified_client(operator)
        now = timezone.localtime()
        date = now.strftime("%Y-%m-%d")
        clock = now.strftime("%H:%M:%S")
        response = client.post(
            reverse("admin:atlas_consentrecord_add"),
            {
                "subject": person.pk,
                "grantor_name": "Synthetic QA",
                "purpose": "Public identity",
                "scope": "identity",
                "obtained_at_0": date,
                "obtained_at_1": clock,
                "valid_from_0": date,
                "valid_from_1": clock,
                "valid_until_0": "",
                "valid_until_1": "",
                "evidence_reference": "QA consent document",
                "recorded_by": "99999",
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        grant = ConsentRecord.objects.get(subject=person)
        self.assertEqual(grant.recorded_by_id, operator.pk)
        self.action(client, "withdraw_grants", grant.pk, "consentrecord")
        grant.refresh_from_db()
        self.assertIsNotNone(grant.withdrawn_at)
        self.assertEqual(AuditLog.objects.filter(entity=person, actor=operator).count(), 2)

    def test_generic_evidence_view_does_not_expose_private_metadata(self):
        officer = self.staff("evidence", ["view_evidencedocument"])
        evidence = EvidenceDocument.objects.create(
            entity=self.entity,
            storage_key="qa/secret.pdf",
            display_name="QA secret",
            content_type="application/pdf",
            size_bytes=10,
            uploaded_by=officer,
        )
        client = self.verified_client(officer)
        response = client.get(reverse("admin:atlas_evidencedocument_change", args=[evidence.pk]))
        self.assertEqual(response.status_code, 403)

    def test_dashboard_counts_are_database_queried_and_permission_scoped(self):
        client = self.verified_client(self.staff("auditor", ["view_passport"]))
        response = client.get(reverse("admin:index"))
        self.assertContains(response, "Operational overview")
        self.assertContains(response, "Draft: <strong>1</strong>", html=True)
        self.assertNotContains(response, "All entity records")
