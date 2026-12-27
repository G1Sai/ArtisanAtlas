"""Exercise actual admin POSTs with a TOTP device and database login lockout.

Requires the OTP admin app, OTP middleware and Axes settings. This module
must be run in the MFA-enabled CI profile before a deployment is approved.
"""

from unittest import skipUnless

from django.apps import apps
from django.contrib.admin import site
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

MFA_CONFIGURED = apps.is_installed("django_otp") and apps.is_installed("axes")


@skipUnless(MFA_CONFIGURED, "OTP + Axes profile not enabled; deployment is not approved")
@override_settings(SECURE_SSL_REDIRECT=False)
class PrivilegedLoginTests(TestCase):
    def setUp(self):
        from django_otp.plugins.otp_totp.models import TOTPDevice

        self.password = "test-only-fictitious-password-21"
        self.user = get_user_model().objects.create_superuser(
            "qa_mfa", "qa@example.invalid", self.password
        )
        self.device = TOTPDevice.objects.create(user=self.user, name="qa_otp", confirmed=True)
        self.client = Client(enforce_csrf_checks=True)
        self.login_url = reverse("admin:login")
        self.index_url = reverse("admin:index")

    def login(self, password, token=None):
        self.client.get(self.login_url)
        data = {
            "username": self.user.username,
            "password": password,
            "next": self.index_url,
            "csrfmiddlewaretoken": self.client.cookies["csrftoken"].value,
        }
        if token is not None:
            data["otp_token"] = str(token).zfill(self.device.digits)
            data["otp_device"] = self.device.persistent_id
        return self.client.post(self.login_url, data)

    def test_admin_site_requires_otp(self):
        from django_otp.oath import totp

        self.assertEqual(site.__class__.__name__, "AtlasOTPAdminSite")
        self.assertEqual(self.login(self.password).status_code, 200)
        self.assertEqual(self.client.get(self.index_url).status_code, 302)
        token = totp(
            self.device.bin_key,
            step=self.device.step,
            t0=self.device.t0,
            digits=self.device.digits,
            drift=self.device.drift,
        )
        response = self.login(self.password, token)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(self.index_url).status_code, 200)

    def test_database_rate_limit_blocks_repeated_password_attempts(self):
        from django_otp.oath import totp

        codes = [self.login("wrong-test-password").status_code for _ in range(6)]
        self.assertIn(429, codes)
        token = totp(self.device.bin_key, digits=self.device.digits)
        self.assertEqual(self.login(self.password, token).status_code, 429)

    def test_forced_password_session_alone_not_admin(self):
        self.client.force_login(self.user, backend="django.contrib.auth.backends.ModelBackend")
        self.assertEqual(self.client.get(self.index_url).status_code, 302)
