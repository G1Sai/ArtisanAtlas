"""First-account enrollment tests; production path requires real DB row locks."""

import time
from base64 import b32encode
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier
from unittest import mock, skipUnless

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import include, path, reverse
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice

from .bootstrap import OTP_LIMIT, PENDING, RATE_LIMIT
from .models import AncestryLock

urlpatterns = [
    path("admin/", admin.site.urls),
    path("admin-setup/", include("atlas.bootstrap_urls")),
]

# Synthetic fixture only, never a deployed setup token/password.
SETUP_TOKEN = "qa-ONLY-fixture-0123456789-AbCdEfGhIjKlMnOpQrStUvWxYz"
PASSWORD = "QA-only-long-passphrase-91"
SETTINGS = {
    "ROOT_URLCONF": __name__,
    "ATLAS_BOOTSTRAP_ENABLED": True,
    "ATLAS_BOOTSTRAP_TOKEN": SETUP_TOKEN,
    "DEBUG": False,
    "ALLOWED_HOSTS": ["testserver"],
    "SECURE_SSL_REDIRECT": True,
    "SESSION_COOKIE_SECURE": True,
    "CSRF_COOKIE_SECURE": True,
    "SESSION_ENGINE": "django.contrib.sessions.backends.db",
}


def secure_get(client, url):
    return client.get(url, secure=True)


def secure_post(client, url, fields, with_csrf=True):
    fields = fields.copy()
    if with_csrf:
        fields["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
    return client.post(url, fields, secure=True, HTTP_ORIGIN="https://testserver")


def begin(client, username="qa-founder", token=SETUP_TOKEN):
    url = reverse("atlas-bootstrap-start")
    secure_get(client, url)
    return secure_post(
        client,
        url,
        {
            "setup_token": token,
            "username": username,
            "email": "qa@example.invalid",
            "password": PASSWORD,
            "password_confirmation": PASSWORD,
        },
    )


def token_at(key, clock):
    totp = TOTP(bytes.fromhex(key), step=30, digits=6)
    totp.time = clock
    return str(totp.token()).zfill(6)


def bad_otp(key):
    valid = {token_at(key, time.time() + offset) for offset in (-30, 0, 30)}
    return next(str(i).zfill(6) for i in range(1000000) if str(i).zfill(6) not in valid)


@override_settings(**SETTINGS)
class BootstrapTests(TestCase):
    def setUp(self):
        AncestryLock.objects.get_or_create(pk=1)
        self.client = Client(enforce_csrf_checks=True)
        self.start_url = reverse("atlas-bootstrap-start")
        self.confirm_url = reverse("atlas-bootstrap-confirm")
        # Local SQLite tests test the workflow only, not locking. Real
        # production fails closed without row locks; Postgres CI tests the race.
        self.lock_support = mock.patch("atlas.bootstrap._database_supports_lock", return_value=True)
        self.lock_support.start()
        self.addCleanup(self.lock_support.stop)

    def test_disabled_weak_token_http_and_query_secret_fail_closed(self):
        with override_settings(ATLAS_BOOTSTRAP_ENABLED=False):
            self.assertEqual(secure_get(self.client, self.start_url).status_code, 404)
        with override_settings(ATLAS_BOOTSTRAP_TOKEN="short"):
            self.assertEqual(secure_get(self.client, self.start_url).status_code, 404)
        with override_settings(SECURE_SSL_REDIRECT=False):
            self.assertIn(self.client.get(self.start_url).status_code, (301, 302, 404))
        self.assertEqual(
            secure_get(self.client, self.start_url + "?setup_token=qa-only").status_code, 404
        )
        with mock.patch("atlas.bootstrap._database_supports_lock", return_value=False):
            self.assertEqual(secure_get(self.client, self.start_url).status_code, 404)
        self.assertEqual(get_user_model().objects.count(), 0)

    def test_csrf_token_required_and_wrong_token_no_account(self):
        secure_get(self.client, self.start_url)
        self.assertEqual(secure_post(self.client, self.start_url, {}, False).status_code, 403)
        response = begin(self.client, token="wrong")
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(PENDING, self.client.session)
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertNotContains(response, PASSWORD, status_code=403)
        self.assertNotContains(response, SETUP_TOKEN, status_code=403)

    def test_same_origin_referrer_preserves_https_csrf_for_both_forms(self):
        response = secure_get(self.client, self.start_url)
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")
        fields = {
            "setup_token": SETUP_TOKEN,
            "username": "qa-referrer-founder",
            "email": "qa@example.invalid",
            "password": PASSWORD,
            "password_confirmation": PASSWORD,
            "csrfmiddlewaretoken": self.client.cookies["csrftoken"].value,
        }
        # Some browser form POSTs omit Origin; HTTPS then needs a same-origin
        # Referer. A valid CSRF cookie alone must still not suffice.
        for headers in ({}, {"HTTP_REFERER": "https://other.example/"}, {"HTTP_ORIGIN": "null"}):
            response = self.client.post(self.start_url, fields, secure=True, **headers)
            self.assertEqual(response.status_code, 403)
            self.assertNotIn(PENDING, self.client.session)
        response = self.client.post(
            self.start_url, fields, secure=True, HTTP_REFERER="https://testserver/admin-setup/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")
        pending = self.client.session[PENDING]
        confirm = {
            "otp_token": token_at(pending["key"], time.time()),
            "csrfmiddlewaretoken": self.client.cookies["csrftoken"].value,
        }
        response = self.client.post(
            self.confirm_url, confirm, secure=True, HTTP_REFERER="https://other.example/"
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(get_user_model().objects.exists())
        response = self.client.post(
            self.confirm_url, confirm, secure=True, HTTP_REFERER="https://testserver/admin-setup/"
        )
        self.assertContains(response, "Founder account activated")
        self.assertEqual(get_user_model().objects.filter(is_superuser=True).count(), 1)

    def test_secure_enrollment_and_actual_admin_login_requires_new_totp(self):
        session = self.client.session
        session["fixation-probe"] = True
        session.save()
        old_session = session.session_key
        response = begin(self.client)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Robots-Tag"], "noindex, nofollow, noarchive")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")
        self.assertNotEqual(old_session, self.client.session.session_key)
        pending = self.client.session[PENDING]
        self.assertNotIn(PASSWORD, repr(pending))
        self.assertNotIn(SETUP_TOKEN, repr(pending))
        secret_key = b32encode(bytes.fromhex(pending["key"])).decode("ascii")
        self.assertContains(response, secret_key)
        self.assertNotContains(secure_get(self.client, self.confirm_url), secret_key)
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertEqual(TOTPDevice.objects.count(), 0)
        now = time.time()
        confirmation_code = token_at(pending["key"], now)
        response = secure_post(self.client, self.confirm_url, {"otp_token": confirmation_code})
        self.assertContains(response, "Founder account activated")
        user = get_user_model().objects.get()
        device = TOTPDevice.objects.get(user=user, confirmed=True)
        self.assertTrue(user.is_superuser and user.is_staff and user.is_active)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertNotIn(PENDING, self.client.session)
        self.assertEqual(secure_get(self.client, self.start_url).status_code, 404)
        login_url = reverse("admin:login")
        secure_get(self.client, login_url)
        fields = {"username": user.username, "password": PASSWORD, "next": reverse("admin:index")}
        self.assertEqual(secure_post(self.client, login_url, fields).status_code, 200)
        # The just-consumed confirmation code is not reusable for admin login.
        fields.update({"otp_device": device.persistent_id, "otp_token": confirmation_code})
        self.assertEqual(secure_post(self.client, login_url, fields).status_code, 200)
        future = now + 90
        fields["otp_token"] = token_at(pending["key"], future)
        with (
            mock.patch("django_otp.plugins.otp_totp.models.time.time", return_value=future),
            mock.patch(
                "django_otp.models.timezone.now",
                return_value=datetime.fromtimestamp(future, tz=timezone.utc),
            ),
        ):
            response = secure_post(self.client, login_url, fields)
        self.assertEqual(
            response.status_code,
            302,
            str(response.context["form"].errors)
            if response.context and "form" in response.context
            else "",
        )
        self.assertEqual(secure_get(self.client, reverse("admin:index")).status_code, 200)

    def test_expired_or_rotated_enrollment_never_creates_user(self):
        self.assertEqual(begin(self.client).status_code, 200)
        pending = self.client.session[PENDING]
        with mock.patch("atlas.bootstrap.time.time", return_value=pending["expires"] + 1):
            response = secure_post(
                self.client, self.confirm_url, {"otp_token": token_at(pending["key"], time.time())}
            )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(get_user_model().objects.exists())
        self.assertNotIn(PENDING, self.client.session)
        self.assertEqual(begin(self.client).status_code, 200)
        with override_settings(ATLAS_BOOTSTRAP_TOKEN=SETUP_TOKEN + "-rotated"):
            self.assertEqual(secure_get(self.client, self.confirm_url).status_code, 404)
        self.assertFalse(get_user_model().objects.exists())

    def test_invalid_otp_is_limited_and_never_activates(self):
        self.assertEqual(begin(self.client).status_code, 200)
        pending = self.client.session[PENDING]
        for _ in range(OTP_LIMIT):
            response = secure_post(
                self.client, self.confirm_url, {"otp_token": bad_otp(pending["key"])}
            )
            self.assertEqual(response.status_code, 400)
        response = secure_post(
            self.client, self.confirm_url, {"otp_token": token_at(pending["key"], time.time())}
        )
        self.assertEqual(response.status_code, 429)
        self.assertFalse(get_user_model().objects.exists())
        self.assertFalse(TOTPDevice.objects.exists())

    def test_global_limit_cannot_be_bypassed_by_new_sessions(self):
        for _ in range(RATE_LIMIT):
            self.assertEqual(begin(Client(enforce_csrf_checks=True), token="bad").status_code, 403)
        self.assertEqual(begin(Client(enforce_csrf_checks=True)).status_code, 429)
        self.assertFalse(get_user_model().objects.exists())

    def test_existing_superuser_any_status_closes_route(self):
        get_user_model().objects.create_user("existing", is_superuser=True, is_active=False)
        self.assertEqual(secure_get(self.client, self.start_url).status_code, 404)
        self.assertEqual(secure_get(self.client, self.confirm_url).status_code, 404)


@skipUnless(connection.features.has_select_for_update, "Real PostgreSQL row locks required")
@override_settings(**SETTINGS)
class BootstrapRaceTests(TransactionTestCase):
    def test_two_valid_sessions_can_only_create_one_founder(self):
        AncestryLock.objects.get_or_create(pk=1)
        clients = [Client(enforce_csrf_checks=True), Client(enforce_csrf_checks=True)]
        for i, client in enumerate(clients):
            self.assertEqual(begin(client, username=f"founder{i}").status_code, 200)
        barrier = Barrier(2)

        def confirm(client):
            close_old_connections()
            try:
                pending = client.session[PENDING]
                token = token_at(pending["key"], time.time())
                barrier.wait(timeout=10)
                return secure_post(
                    client, reverse("atlas-bootstrap-confirm"), {"otp_token": token}
                ).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(confirm, clients))
        self.assertCountEqual(statuses, [200, 404])
        self.assertEqual(get_user_model().objects.filter(is_superuser=True).count(), 1)
        self.assertEqual(TOTPDevice.objects.filter(confirmed=True).count(), 1)
