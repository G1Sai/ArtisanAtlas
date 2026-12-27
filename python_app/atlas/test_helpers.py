"""Isolated test fixtures; real login and MFA are separately tested via admin POST."""

from django.contrib.auth import get_user_model
from django.utils import timezone
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.plugins.otp_totp.models import TOTPDevice

from .models import ConsentRecord, Passport
from .services import change_status


def grant_consent(
    entity, actor=None, scopes=("identity", "relationships", "description", "attributes")
):
    if actor is None:
        actor = get_user_model().objects.create_user(username=f"fixture-{entity.pk}")
    return [
        ConsentRecord.objects.create(
            subject=entity,
            grantor_name="Synthetic test grantor",
            scope=scope,
            purpose="Synthetic test publication",
            recorded_by=actor,
            evidence_reference="test-fixture-only",
        )
        for scope in scopes
    ]


def revoke_consent(entity):
    for record in entity.consent_records.filter(withdrawn_at__isnull=True):
        record.withdrawn_at = timezone.now()
        record.save(update_fields=["withdrawn_at"])


def approved_publish(passport, actor):
    passport.refresh_from_db()
    if passport.status == Passport.Status.DRAFT:
        change_status(passport.pk, actor, Passport.Status.UNDER_REVIEW)
    return change_status(passport.pk, actor, Passport.Status.PUBLISHED)


def verified_session(client, user):
    client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
    device = TOTPDevice.objects.create(user=user, name="synthetic-test-device", confirmed=True)
    session = client.session
    session[DEVICE_ID_SESSION_KEY] = device.persistent_id
    session.save()
