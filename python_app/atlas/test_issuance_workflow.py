from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import AuditLog, Category, Entity, Kind, Passport, PassportIssuance, Relationship
from .services import change_status, withdraw_consent
from .test_helpers import approved_publish, grant_consent


@override_settings(SECURE_SSL_REDIRECT=False)
class IssuanceWorkflowTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.owner = users.objects.create_superuser("test-owner", password=None)
        self.operator = users.objects.create_user("test-operator", is_staff=True)
        self.operator.user_permissions.add(
            Permission.objects.get(codename="change_passport", content_type__app_label="atlas")
        )
        self.entity = Entity.objects.create(
            kind=Kind.PRODUCT, name="Synthetic product", category=Category.WOOD
        )
        self.passport = Passport.objects.create(entity=self.entity)

    def test_generic_change_does_not_allow_issuing(self):
        with self.assertRaises(PermissionDenied):
            change_status(self.passport.pk, self.operator, Passport.Status.PUBLISHED)
        with self.assertRaises(ValidationError):
            change_status(self.passport.pk, self.owner, Passport.Status.PUBLISHED)

    def test_transaction_rollback_on_audit_failure(self):
        change_status(self.passport.pk, self.owner, Passport.Status.UNDER_REVIEW)
        with patch.object(
            AuditLog.objects, "create", side_effect=RuntimeError("synthetic failure")
        ):
            with self.assertRaises(RuntimeError):
                change_status(self.passport.pk, self.owner, Passport.Status.PUBLISHED)
        self.passport.refresh_from_db()
        self.assertEqual(self.passport.status, Passport.Status.UNDER_REVIEW)
        self.assertFalse(PassportIssuance.objects.filter(passport=self.passport).exists())
        self.assertEqual(self.passport.versions.count(), 1)

    def test_retry_and_suspension_workflow(self):
        first = approved_publish(self.passport, self.owner)
        second = change_status(self.passport.pk, self.owner, Passport.Status.PUBLISHED)
        self.assertEqual(first.public_id, second.public_id)
        self.assertEqual(PassportIssuance.objects.filter(passport=self.passport).count(), 1)
        self.assertEqual(self.passport.versions.count(), 2)
        change_status(self.passport.pk, self.owner, Passport.Status.SUSPENDED)
        self.assertEqual(
            self.client.get(reverse("passport", args=[first.public_id])).status_code, 404
        )
        change_status(self.passport.pk, self.owner, Passport.Status.UNDER_REVIEW)
        change_status(self.passport.pk, self.owner, Passport.Status.PUBLISHED)
        self.assertEqual(PassportIssuance.objects.filter(passport=self.passport).count(), 1)
        self.assertEqual(self.passport.versions.count(), 5)
        change_status(self.passport.pk, self.owner, Passport.Status.WITHDRAWN)
        with self.assertRaises(ValidationError):
            change_status(self.passport.pk, self.owner, Passport.Status.UNDER_REVIEW)

    def test_scoped_consent_and_reverse_links(self):
        person = Entity.objects.create(
            kind=Kind.ARTISAN, name="Synthetic maker", description="Restricted description"
        )
        p = Passport.objects.create(entity=person)
        identity = grant_consent(person, self.owner, scopes=("identity",))[0]
        approved_publish(p, self.owner)
        approved_publish(self.passport, self.owner)
        Relationship.objects.create(
            source=self.entity, target=person, kind="produced_by", published=True
        )
        self.assertNotContains(
            self.client.get(reverse("passport", args=[p.public_id])), "Restricted description"
        )
        self.assertNotContains(
            self.client.get(reverse("passport", args=[self.passport.public_id])), "Synthetic maker"
        )
        grant_consent(person, self.owner, scopes=("relationships",))
        self.assertContains(
            self.client.get(reverse("passport", args=[self.passport.public_id])), "Synthetic maker"
        )
        withdraw_consent(identity.pk, self.owner)
        self.assertEqual(self.client.get(reverse("passport", args=[p.public_id])).status_code, 404)
        self.assertNotContains(
            self.client.get(reverse("passport", args=[self.passport.public_id])), "Synthetic maker"
        )
