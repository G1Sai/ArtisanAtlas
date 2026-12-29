"""One-time, explicitly enabled founder enrollment.

No account exists until a server-generated TOTP key is proven. A fixed global
rate-limit window and the first-account check use PostgreSQL row locks. No
request-body secrets are sent through the login-failure logger.
"""

import re
import secrets
import time
from base64 import b32encode
from datetime import timedelta
from functools import wraps

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import HttpResponse, HttpResponseNotFound
from django.shortcuts import render
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice

from .models import AncestryLock

PENDING = "atlas_founder_enrollment"
ENROLLMENT_SECONDS = 600
RATE_WINDOW = timedelta(minutes=15)
RATE_LIMIT = 10
OTP_LIMIT = 5
TOKEN_FORMAT = re.compile(r"^[A-Za-z0-9_-]{43,128}$")


class FounderForm(forms.Form):
    setup_token = forms.CharField(
        max_length=128, strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "off"})
    )
    username = forms.CharField(max_length=150, validators=[UnicodeUsernameValidator()])
    email = forms.EmailField(max_length=254)
    password = forms.CharField(
        min_length=14,
        max_length=128,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password_confirmation = forms.CharField(
        min_length=14,
        max_length=128,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        if password:
            if password != cleaned.get("password_confirmation"):
                self.add_error("password_confirmation", "Passwords must match.")
            user = get_user_model()(
                username=cleaned.get("username", ""), email=cleaned.get("email", "")
            )
            validate_password(password, user=user)
        return cleaned


class OTPForm(forms.Form):
    otp_token = forms.RegexField(
        regex=r"^[0-9]{6}$",
        min_length=6,
        max_length=6,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
    )


def _token():
    candidate = getattr(settings, "ATLAS_BOOTSTRAP_TOKEN", "")
    # Require an independently generated 32-byte base64url or equivalent
    # setup secret. Length/variety are sanity checks, not proof of randomness.
    if (
        getattr(settings, "ATLAS_BOOTSTRAP_ENABLED", False) is True
        and not settings.DEBUG
        and settings.SESSION_ENGINE == "django.contrib.sessions.backends.db"
        and settings.SESSION_COOKIE_SECURE
        and settings.CSRF_COOKIE_SECURE
        and isinstance(candidate, str)
        and TOKEN_FORMAT.fullmatch(candidate)
        and len(set(candidate)) >= 16
        and not constant_time_compare(candidate, settings.SECRET_KEY)
    ):
        return candidate
    return None


def _fingerprint(token):
    return salted_hmac("atlas.bootstrap.enrollment", token).hexdigest()


def _headers(response):
    response["Cache-Control"] = "no-store, private, max-age=0"
    response["Pragma"] = "no-cache"
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    # HTTPS CSRF checks need an Origin or same-origin Referer on form POSTs.
    # Disclose no referrer to other origins; never disable CSRF validation.
    response["Referrer-Policy"] = "same-origin"
    response["X-Frame-Options"] = "DENY"
    response["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; "
        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


def _header_protected(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        return _headers(view(request, *args, **kwargs))

    return wrapped


def _closed(request):
    # Same response for a disabled/invalid/misconfigured route and completed setup.
    if PENDING in request.session:
        request.session.flush()
    return _headers(HttpResponseNotFound("Not found."))


def _database_supports_lock():
    return connection.features.has_select_for_update


def _available(request, token):
    return (
        token is not None
        and request.is_secure()
        and not request.GET
        and not request.user.is_authenticated
        # SQLite row locking is insufficient for a public bootstrap route.
        and _database_supports_lock()
        and AncestryLock.objects.filter(pk=1).exists()
        and not get_user_model().objects.filter(is_superuser=True).exists()
    )


@sensitive_variables()
def _consume_counter(key, limit, window):
    """Consume a fixed-window slot in the DB, with no IP/body logs.

    Caller holds the seeded AncestryLock row. The counter is an independent,
    HMAC-keyed expired-session record, never a browser session cookie and
    contains only a counter. A global limit deliberately fails closed even
    behind a proxy with unknown trusted-client-IP forwarding.
    """
    now = timezone.now()
    row = Session.objects.select_for_update().filter(pk=key).first()
    expiry = now + window
    count = 0
    if row is not None and row.expire_date > now:
        expiry = row.expire_date
        count = SessionStore().decode(row.session_data).get("bootstrap_count")
        if not isinstance(count, int) or not 0 <= count <= limit:
            return False
    if count >= limit:
        return False
    Session.objects.update_or_create(
        session_key=key,
        defaults={
            "session_data": SessionStore().encode({"bootstrap_count": count + 1}),
            "expire_date": expiry,
        },
    )
    return True


@sensitive_variables()
def _allow_post(token):
    return _consume_counter(
        salted_hmac("atlas.bootstrap.throttle", token).hexdigest(), RATE_LIMIT, RATE_WINDOW
    )


@sensitive_variables()
def _allow_otp(token, session_key):
    # Independent database counter, not a browser session field: concurrent
    # session middleware writes cannot roll back the failed-attempt count.
    return _consume_counter(
        salted_hmac("atlas.bootstrap.otp-throttle", token + session_key).hexdigest(),
        OTP_LIMIT,
        timedelta(seconds=ENROLLMENT_SECONDS),
    )


def _rate_limited(request):
    if PENDING in request.session:
        request.session.flush()
    response = HttpResponse("Setup temporarily unavailable. Try again later.", status=429)
    response["Retry-After"] = str(int(RATE_WINDOW.total_seconds()))
    return _headers(response)


@sensitive_variables()
def _enroll(request, pending, *, show_key, form=None, status=200):
    key = b32encode(bytes.fromhex(pending["key"])).decode("ascii") if show_key else None
    return _headers(
        render(
            request,
            "bootstrap/enroll.html",
            {"form": form or OTPForm(), "enrollment_key": key},
            status=status,
        )
    )


@sensitive_variables()
def _pending(request, token):
    pending = request.session.get(PENDING)
    if (
        not isinstance(pending, dict)
        or pending.get("expires", 0) <= int(time.time())
        or not constant_time_compare(pending.get("fingerprint", ""), _fingerprint(token))
    ):
        if PENDING in request.session:
            request.session.flush()
        return None
    return pending


@sensitive_post_parameters()
@sensitive_variables()
@_header_protected
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def start(request):
    token = _token()
    if not _available(request, token):
        return _closed(request)
    if request.method == "GET":
        return _headers(render(request, "bootstrap/start.html", {"form": FounderForm()}))
    with transaction.atomic():
        AncestryLock.objects.select_for_update().get(pk=1)
        if get_user_model().objects.filter(is_superuser=True).exists():
            return _closed(request)
        if not _allow_post(token):
            return _rate_limited(request)
        supplied = request.POST.get("setup_token", "")
        # Verify the bearer secret before any expensive password hashing or
        # account error detail. Unicode/oversized values cannot match.
        if not constant_time_compare(supplied, token):
            if PENDING in request.session:
                request.session.flush()
            return _headers(
                render(
                    request,
                    "bootstrap/start.html",
                    {"form": FounderForm(), "error": "Setup could not be authorised."},
                    status=403,
                )
            )
        form = FounderForm(request.POST)
        if not form.is_valid():
            return _headers(render(request, "bootstrap/start.html", {"form": form}, status=400))
        data = form.cleaned_data
        if get_user_model().objects.filter(username=data["username"]).exists():
            return _headers(
                render(
                    request,
                    "bootstrap/start.html",
                    {
                        "form": FounderForm(),
                        "error": "Setup could not be completed. Choose different activation details.",
                    },
                    status=400,
                )
            )
        # Destroy any pre-existing fixation/cookie and persist only a password
        # hash and TOTP enrollment key in server-side DB session for ten minutes.
        request.session.flush()
        pending = {
            "username": data["username"],
            "email": data["email"],
            "password_hash": make_password(data["password"]),
            "key": secrets.token_hex(20),
            "expires": int(time.time()) + ENROLLMENT_SECONDS,
            "fingerprint": _fingerprint(token),
        }
        request.session[PENDING] = pending
        request.session.set_expiry(ENROLLMENT_SECONDS)
    return _enroll(request, pending, show_key=True)


@sensitive_post_parameters()
@sensitive_variables()
@_header_protected
@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def confirm(request):
    token = _token()
    if not _available(request, token):
        return _closed(request)
    pending = _pending(request, token)
    if pending is None:
        return _closed(request)
    if request.method == "GET":
        # GET may display the confirmation form, never a key or secret.
        return _enroll(request, pending, show_key=False)
    with transaction.atomic():
        AncestryLock.objects.select_for_update().get(pk=1)
        if get_user_model().objects.filter(is_superuser=True).exists():
            return _closed(request)
        if not _allow_post(token):
            return _rate_limited(request)
        # Read the latest persisted pending session after acquiring the global
        # lock so parallel confirmation requests cannot revive expired or
        # exhausted attempts.
        if not request.session.session_key:
            return _closed(request)
        persisted = SessionStore(session_key=request.session.session_key).load()
        pending = persisted.get(PENDING)
        if (
            not isinstance(pending, dict)
            or pending.get("expires", 0) <= int(time.time())
            or not constant_time_compare(pending.get("fingerprint", ""), _fingerprint(token))
        ):
            return _closed(request)
        if not _allow_otp(token, request.session.session_key):
            request.session.flush()
            return _headers(HttpResponse("Setup expired. Restart enrollment.", status=429))
        form = OTPForm(request.POST)
        totp = TOTP(bytes.fromhex(pending["key"]), step=30, t0=0, digits=6, drift=0)
        totp.time = time.time()
        verified = form.is_valid() and totp.verify(int(form.cleaned_data["otp_token"]), 1)
        # No user or device is created prior to successful TOTP confirmation.
        if not verified:
            form.add_error(None, "The authentication code was not accepted.")
            return _enroll(request, pending, show_key=False, form=form, status=400)
        User = get_user_model()
        if User.objects.filter(username=pending["username"]).exists():
            return _closed(request)
        try:
            with transaction.atomic():
                user = User(
                    username=pending["username"],
                    email=pending["email"],
                    password=pending["password_hash"],
                    is_active=True,
                    is_staff=True,
                    is_superuser=True,
                )
                user.full_clean()
                user.save(force_insert=True)
                TOTPDevice.objects.create(
                    user=user,
                    name="Founder authenticator",
                    key=pending["key"],
                    confirmed=True,
                    step=30,
                    t0=0,
                    digits=6,
                    tolerance=1,
                    drift=totp.drift,
                    last_t=totp.t(),
                )
        except (IntegrityError, ValidationError):
            return _closed(request)
        # Never let a bootstrap session become an authenticated admin session.
        # The login requires fresh password and a NEW TOTP time-step, not replay.
        request.session.flush()
    return _headers(render(request, "bootstrap/complete.html"))
