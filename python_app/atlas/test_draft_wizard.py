import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.plugins.otp_totp.models import TOTPDevice

from .models import AuditLog, Category, ConsentRecord, Entity, Kind, Passport, Relationship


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
        self.assertRedirects(first, reverse("admin:complete_passport", args=[passport.pk]))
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

    def test_completion_private_permissions_and_readiness(self):
        data = self.data()
        result = self.client.post(self.url, data)
        passport = Passport.objects.get()
        url = result.url
        self.assertEqual(Client().get(url).status_code, 403)
        response = self.client.get(url)
        self.assertContains(response, "Publication permission enabled")
        self.assertContains(response, "Needs attention")
        self.assertNotContains(response, "Record scoped consent")
        self.assertNotContains(response, "Link related record")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(self.client.post(url).status_code, 405)
        self.user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="atlas",
                codename__in=[
                    "add_relationship",
                    "manage_consent",
                    "add_consentrecord",
                ],
            )
        )
        response = self.client.get(url)
        self.assertContains(response, f"source={passport.entity_id}")
        self.assertContains(response, f"subject={passport.entity_id}")
        self.assertEqual(Passport.objects.get().status, Passport.Status.DRAFT)

    def test_related_record_added_through_existing_guarded_admin(self):
        self.user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="atlas",
                codename__in=["add_relationship", "view_relationship"],
            )
        )
        data = self.data()
        url = self.client.post(self.url, data).url
        passport = Passport.objects.get()
        target = Entity.objects.create(kind=Kind.ARTISAN, name="Related test record")
        add_url = reverse("admin:atlas_relationship_add")
        response = self.client.get(add_url + f"?source={passport.entity_id}")
        self.assertEqual(
            response.context["adminform"].form.initial["source"], str(passport.entity_id)
        )
        fields = {
            "source": str(passport.entity_id),
            "target": str(target.pk),
            "kind": "produced_by",
        }
        self.assertEqual(self.client.post(add_url, fields).status_code, 302)
        edge = Relationship.objects.get()
        self.assertFalse(edge.published)
        self.assertContains(self.client.get(url), "Related test record")
        # Duplicate retries do not create a second edge.
        self.assertEqual(self.client.post(add_url, fields).status_code, 200)
        self.assertEqual(Relationship.objects.count(), 1)

    def test_consent_reference_and_preview_remain_private(self):
        self.user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="atlas",
                codename__in=[
                    "add_consentrecord",
                    "manage_consent",
                    "view_consentrecord",
                ],
            )
        )
        data = {**self.data(), "kind": Kind.ARTISAN, "category_definition": ""}
        url = self.client.post(self.url, data).url
        passport = Passport.objects.get()
        self.assertNotContains(self.client.get(url), "Proposed description")
        now = timezone.localtime()
        add_url = reverse("admin:atlas_consentrecord_add")
        response = self.client.get(add_url + f"?subject={passport.entity_id}")
        self.assertEqual(
            response.context["adminform"].form.initial["subject"], str(passport.entity_id)
        )
        fields = {
            "subject": str(passport.entity_id),
            "grantor_name": "Private grantor",
            "purpose": "Public identity",
            "scope": "identity",
            "obtained_at_0": now.strftime("%Y-%m-%d"),
            "obtained_at_1": now.strftime("%H:%M:%S"),
            "valid_from_0": now.strftime("%Y-%m-%d"),
            "valid_from_1": now.strftime("%H:%M:%S"),
            "valid_until_0": "",
            "valid_until_1": "",
            "evidence_reference": "Private evidence reference",
            "_save": "Save",
        }
        self.assertEqual(self.client.post(add_url, fields).status_code, 302)
        self.assertEqual(ConsentRecord.objects.count(), 1)
        response = self.client.get(url)
        for private in ("Private grantor", "Private evidence reference", "Proposed description"):
            self.assertNotContains(response, private)
        self.assertContains(response, "Identity consent satisfied (where required)")
        self.assertEqual(
            Client().get(reverse("passport", args=[passport.public_id])).status_code, 404
        )
