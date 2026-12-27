from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import AuditLog, Category, Entity, Kind, Passport, Relationship
from .services import transition
from .test_helpers import approved_publish, grant_consent, revoke_consent, verified_session


@override_settings(SECURE_SSL_REDIRECT=False)
class PassportTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "owner", "owner@example.invalid", "test-only-password-123"
        )
        self.product = Entity.objects.create(
            kind=Kind.PRODUCT, name="Example product", category=Category.WOOD
        )
        self.person = Entity.objects.create(kind=Kind.ARTISAN, name="Example maker", consent=True)
        self.p = Passport.objects.create(entity=self.product)
        self.a = Passport.objects.create(entity=self.person)
        grant_consent(self.person, self.admin)

    def url(self, p):
        return reverse("passport", args=[p.public_id])

    def test_lifecycle_and_reverse(self):
        self.assertEqual(self.client.get(self.url(self.p)).status_code, 404)
        approved_publish(self.p, self.admin)
        approved_publish(self.a, self.admin)
        Relationship.objects.create(
            source=self.product, target=self.person, kind="produced_by", published=True
        )
        self.assertContains(self.client.get(self.url(self.p)), "Example maker")
        self.assertContains(self.client.get(self.url(self.a)), "Example product")
        approved_publish(self.p, self.admin)
        self.assertEqual(AuditLog.objects.filter(passport=self.p).count(), 2)
        transition(self.p.pk, self.admin, False)
        self.assertEqual(self.client.get(self.url(self.p)).status_code, 410)
        self.assertNotContains(self.client.get(self.url(self.a)), "Example product")

    def test_consent(self):
        revoke_consent(self.person)
        with self.assertRaises(ValidationError):
            approved_publish(self.a, self.admin)
        grant_consent(self.person, self.admin)
        approved_publish(self.a, self.admin)
        revoke_consent(self.person)
        self.assertEqual(self.client.get(self.url(self.a)).status_code, 404)

    def test_qr_permissions(self):
        approved_publish(self.p, self.admin)
        url = reverse("qr", args=[self.p.public_id])
        self.assertEqual(self.client.get(url).status_code, 302)
        verified_session(self.client, self.admin)
        self.assertEqual(self.client.get(url)["Content-Type"], "image/svg+xml")

    def test_invalid_link(self):
        with self.assertRaises(ValidationError):
            Relationship(source=self.person, target=self.product, kind="contains").full_clean()

    def test_immutable_identifier(self):
        self.p.public_id = "replacement"
        with self.assertRaises(ValidationError):
            self.p.save()

    def test_withdrawal_is_terminal(self):
        approved_publish(self.p, self.admin)
        transition(self.p.pk, self.admin, False)
        with self.assertRaises(ValidationError):
            approved_publish(self.p, self.admin)
        self.assertEqual(self.client.get(self.url(self.p)).status_code, 410)

    def test_invalid_direct_link_creation_is_rejected(self):
        with self.assertRaises(ValidationError):
            Relationship.objects.create(source=self.person, target=self.product, kind="contains")

    def test_directory_does_not_cache_consent_sensitive_records(self):
        approved_publish(self.a, self.admin)
        response = self.client.get(reverse("directory"))
        self.assertContains(response, "Example maker")
        self.assertIn("no-store", response["Cache-Control"])
        revoke_consent(self.person)
        self.assertNotContains(self.client.get(reverse("directory")), "Example maker")

    def test_direct_admin_qr_permission_restricted(self):
        approved_publish(self.p, self.admin)
        user = get_user_model().objects.create_user(
            "staff", password="only-test-password", is_staff=True
        )
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("qr", args=[self.p.public_id])).status_code, 403)

    def test_bimi_asset(self):
        import hashlib

        response = self.client.get(reverse("bimi"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/svg+xml")
        content = b"".join(response.streaming_content)
        self.assertEqual(
            hashlib.sha256(content).hexdigest(),
            "7fa8541c3a075ebc11edfa53e71dbcf22ab965e80aa88e3dc08cce71b4a346cc",
        )
