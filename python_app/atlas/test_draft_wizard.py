import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.plugins.otp_totp.models import TOTPDevice

from .models import AuditLog, Category, Entity, Kind, Passport


@override_settings(SECURE_SSL_REDIRECT=False)
class DraftWizardTests(TestCase):
    def setUp(self):
        self.url = reverse("admin:start_passport")
        self.category = Category.objects.get(slug=Category.WOOD)
        self.user = self.staff("editor")
        self.client = self.verified_client(self.user)

    def staff(self, name, full=True):
        user = get_user_model().objects.create_user(name, is_staff=True)
        codes = ["add_entity", "view_entity", "view_passport"]
        if full:
            codes.append("add_passport")
        user.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="atlas", codename__in=codes)
        )
        return user

    def verified_client(self, user, *, csrf=False):
        device = TOTPDevice.objects.create(user=user, name="test", confirmed=True)
        client = Client(enforce_csrf_checks=csrf)
        client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
        session = client.session
        session[DEVICE_ID_SESSION_KEY] = device.persistent_id
        session.save()
        return client

    def data(self, client=None):
        client = client or self.client
        page = client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertIn("no-store", page.headers["Cache-Control"])
        token = re.search(r'name="token" value="([^"]+)"', page.content.decode()).group(1)
        return {
            "token": token,
            "kind": Kind.PRODUCT,
            "name": "Test item",
            "category_definition": self.category.pk,
            "description": "Proposed description",
        }

    def test_start_and_retry_create_one_private_draft(self):
        data = self.data()
        self.assertContains(self.client.get(reverse("admin:index")), "Start a passport draft")
        first = self.client.post(self.url, data)
        passport = Passport.objects.get()
        self.assertRedirects(first, reverse("admin:atlas_passport_change", args=[passport.pk]))
        second = self.client.post(self.url, data)
        self.assertEqual(second.url, first.url)
        self.assertEqual(Entity.objects.count(), 1)
        self.assertEqual(Passport.objects.count(), 1)
        self.assertEqual(AuditLog.objects.filter(action="draft_created").count(), 1)
        self.assertFalse(passport.entity.publication_allowed)
        self.assertEqual(passport.status, Passport.Status.DRAFT)
        self.assertEqual(
            Client().get(reverse("passport", args=[passport.public_id])).status_code, 404
        )

    def test_requires_permission_and_verified_session(self):
        limited = self.verified_client(self.staff("limited", full=False))
        self.assertEqual(limited.get(self.url).status_code, 403)
        self.assertEqual(limited.post(self.url, self.data()).status_code, 403)
        self.assertNotContains(limited.get(reverse("admin:index")), "Start a passport draft")
        unverified = Client()
        unverified.force_login(self.user, backend="django.contrib.auth.backends.ModelBackend")
        self.assertEqual(unverified.get(self.url).status_code, 403)
        self.assertEqual(Client().get(self.url).status_code, 403)
        self.assertFalse(Passport.objects.exists())

    def test_invalid_category_and_token_do_not_create_any_records(self):
        data = self.data()
        result = self.client.post(self.url, {**data, "category_definition": ""})
        self.assertContains(result, "Choose a product category")
        other = self.verified_client(self.staff("other"))
        result = other.post(self.url, data)
        self.assertContains(result, "draft could not be saved")
        self.assertFalse(Entity.objects.exists())
        self.assertFalse(Passport.objects.exists())

    def test_csrf_required(self):
        client = self.verified_client(self.user, csrf=True)
        data = self.data(client)
        self.assertEqual(client.post(self.url, data).status_code, 403)
        self.assertFalse(Passport.objects.exists())
