"""Security controls tested without touching a deployed system."""

from io import StringIO

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from .models import Category, Entity, Kind, Passport
from .security_policy import ROLE_PERMISSIONS, require_staff_permission, staff_has_permission


@override_settings(SECURE_SSL_REDIRECT=False)
class BaselineSecurityControlsTests(TestCase):
    def setUp(self):
        self.password = "test-only-fictitious-password-21"
        self.User = get_user_model()
        self.owner = self.User.objects.create_superuser(
            "qa_owner", "qa@example.invalid", self.password
        )
        self.staff = self.User.objects.create_user(
            "qa_staff", password=self.password, is_staff=True
        )
        self.plain = self.User.objects.create_user("qa_plain", password=self.password)
        self.disabled = self.User.objects.create_user(
            "qa_disabled", password=self.password, is_staff=True, is_active=False
        )

    def test_disabled_user_cannot_login(self):
        self.assertIsNone(
            authenticate(
                request=RequestFactory().post("/admin/login/"),
                username=self.disabled.username,
                password=self.password,
            )
        )

    def test_anonymous_and_nonstaff_admin_denied(self):
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)
        self.client.force_login(self.plain)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)

    def test_admin_login_rejects_missing_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.get(reverse("admin:login"))
        response = client.post(
            reverse("admin:login"),
            {"username": self.owner.username, "password": self.password, "next": "/admin/"},
        )
        self.assertEqual(response.status_code, 403)

    def test_login_rotates_session_key(self):
        client = Client()
        session = client.session
        session["qa_probe"] = True
        session.save()
        before = session.session_key
        device = TOTPDevice.objects.create(user=self.owner, name="fixture", confirmed=True)
        response = client.post(
            reverse("admin:login"),
            {
                "username": self.owner.username,
                "password": self.password,
                "otp_token": str(totp(device.bin_key, digits=device.digits)).zfill(device.digits),
                "otp_device": device.persistent_id,
                "next": "/admin/",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertNotEqual(before, client.session.session_key)

    def test_draft_passport_hidden_and_qr_denied(self):
        product = Entity.objects.create(
            kind=Kind.PRODUCT, name="QA fixture", category=Category.WOOD
        )
        passport = Passport.objects.create(entity=product)
        self.assertEqual(
            self.client.get(reverse("passport", args=[passport.public_id])).status_code, 404
        )
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("qr", args=[passport.public_id])).status_code, 403)

    def test_search_query_is_escaped(self):
        term = '<img src=x onerror="alert(1)">'
        response = self.client.get(reverse("directory"), {"q": term})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, term)
        self.assertContains(response, "&lt;img")

    def test_sql_style_search_is_a_literal(self):
        Entity.objects.create(kind=Kind.ARTISAN, name="QA confidential fixture")
        response = self.client.get(reverse("directory"), {"q": "' OR '1'='1"})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "QA confidential fixture")


class RolePolicyTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("operator", is_staff=True)
        permission = Permission.objects.get(
            content_type__app_label="atlas", codename="view_passport"
        )
        self.user.user_permissions.add(permission)

    def test_sensitive_action_fails_closed_without_otp(self):
        self.assertFalse(staff_has_permission(self.user, "atlas.view_passport"))
        with self.assertRaises(PermissionDenied):
            require_staff_permission(self.user, "atlas.view_passport")

    def test_mfa_does_not_override_model_permission(self):
        # OTPMiddleware supplies this method after the proven OTP challenge.
        self.user.is_verified = lambda: True
        self.assertTrue(staff_has_permission(self.user, "atlas.view_passport"))
        self.assertFalse(staff_has_permission(self.user, "atlas.change_passport"))
        self.user.is_active = False
        self.assertFalse(staff_has_permission(self.user, "atlas.view_passport"))

    def test_roles_do_not_grant_destructive_or_auth_permissions(self):
        all_permissions = set().union(*ROLE_PERMISSIONS.values())
        self.assertFalse(any(p.startswith("delete_") for p in all_permissions))
        self.assertFalse(any(p.endswith(("user", "group")) for p in all_permissions))
        self.assertNotIn("issue_passport", ROLE_PERMISSIONS["Atlas Data Entry"])
        self.assertNotIn("review_claim", ROLE_PERMISSIONS["Atlas Data Entry"])
        self.assertNotIn("view_private_evidence", ROLE_PERMISSIONS["Atlas Auditor"])
        self.assertNotIn("review_passport", ROLE_PERMISSIONS["Atlas Passport Issuer"])

    def test_group_configuration_preview_does_not_mutate(self):
        count = Group.objects.count()
        output = StringIO()
        call_command("configure_atlas_roles", stdout=output)
        self.assertIn("Preview only", output.getvalue())
        self.assertEqual(Group.objects.count(), count)

    @override_settings(ATLAS_ROLE_POLICY_ENFORCED=False)
    def test_group_configuration_refuses_unenforced_policy(self):
        count = Group.objects.count()
        with self.assertRaises(CommandError):
            call_command("configure_atlas_roles", apply=True, stdout=StringIO())
        self.assertEqual(Group.objects.count(), count)
