"""Transactional publication and claim review services.

Mutations are permission-checked here as well as at the administrative entry point.
Public visibility is evaluated against current consent, never historical snapshots.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from .models import (
    AuditLog,
    Claim,
    ConsentRecord,
    Entity,
    Passport,
    PassportIssuance,
    PassportVersion,
    VerificationRecord,
    validate_required_attributes,
)


def require_staff_permission(actor, codename):
    if not (actor.is_active and actor.is_staff and actor.has_perm(f"atlas.{codename}")):
        raise PermissionDenied("You do not have permission for this operation.")


PERMISSION = {
    Passport.Status.UNDER_REVIEW: "review_passport",
    Passport.Status.PUBLISHED: "issue_passport",
    Passport.Status.SUSPENDED: "suspend_passport",
    Passport.Status.WITHDRAWN: "withdraw_passport",
}
ALLOWED_TRANSITIONS = {
    Passport.Status.DRAFT: {Passport.Status.UNDER_REVIEW, Passport.Status.WITHDRAWN},
    Passport.Status.UNDER_REVIEW: {Passport.Status.PUBLISHED, Passport.Status.WITHDRAWN},
    Passport.Status.PUBLISHED: {Passport.Status.SUSPENDED, Passport.Status.WITHDRAWN},
    Passport.Status.SUSPENDED: {Passport.Status.UNDER_REVIEW, Passport.Status.WITHDRAWN},
    Passport.Status.WITHDRAWN: set(),
}


def _snapshot(passport):
    entity = passport.entity
    # Internal history captures content at each approval, not private consent evidence.
    return {
        "public_id": passport.public_id,
        "status": passport.status,
        "entity_id": str(entity.pk),
        "entity_type": entity.kind,
        "name": entity.name,
        "category": entity.category,
        "description": entity.description if entity.permits_public_scope("description") else "",
        "issued_at": passport.issued_at.isoformat() if passport.issued_at else None,
    }


def _record_version(passport, actor, reason):
    version = passport.versions.aggregate(last=Max("version"))["last"] or 0
    return PassportVersion.objects.create(
        passport=passport,
        version=version + 1,
        snapshot=_snapshot(passport),
        created_by=actor,
        reason=reason,
    )


@transaction.atomic
def change_status(passport_id, actor, target, *, reason=""):
    if target not in PERMISSION:
        raise ValidationError("Unsupported passport transition.")
    require_staff_permission(actor, PERMISSION[target])
    entity_id = Passport.objects.values_list("entity_id", flat=True).get(pk=passport_id)
    # Match the entity-first lock order used for consent withdrawal.
    Entity.objects.select_for_update().get(pk=entity_id)
    passport = Passport.objects.select_for_update().select_related("entity").get(pk=passport_id)
    if passport.status == target:
        return passport  # Retry is idempotent; do not add duplicate versions/issuance.
    if target not in ALLOWED_TRANSITIONS[passport.status]:
        raise ValidationError("This passport cannot move to the requested status.")
    previous = passport.status
    if target == Passport.Status.PUBLISHED:
        passport.entity.full_clean()
        validate_required_attributes(passport.entity)
        if not passport.entity.permits_public_scope("identity"):
            raise ValidationError("Active identity publication consent is required.")
        passport.issued_at = passport.issued_at or timezone.now()
        PassportIssuance.objects.get_or_create(
            passport=passport, defaults={"issued_by": actor, "issued_at": passport.issued_at}
        )
    passport.status = target
    passport.responsible_administrator = actor
    passport.save(update_fields=["status", "issued_at", "responsible_administrator", "updated_at"])
    _record_version(passport, actor, reason or target)
    AuditLog.objects.create(
        actor=actor,
        passport=passport,
        entity=passport.entity,
        action=target,
        details={"previous_status": previous, "reason": reason[:250]},
    )
    return passport


def transition(passport_id, actor, publish):
    """Backward-compatible entry point; publication requires an actual review state."""
    return change_status(
        passport_id, actor, Passport.Status.PUBLISHED if publish else Passport.Status.WITHDRAWN
    )


@transaction.atomic
def withdraw_consent(consent_id, actor):
    require_staff_permission(actor, "manage_consent")
    entity_id = ConsentRecord.objects.values_list("subject_id", flat=True).get(pk=consent_id)
    Entity.objects.select_for_update().get(pk=entity_id)
    consent = ConsentRecord.objects.select_for_update().get(pk=consent_id)
    if not consent.withdrawn_at:
        consent.withdrawn_at = timezone.now()
        consent.save(update_fields=["withdrawn_at"])
        AuditLog.objects.create(
            actor=actor,
            entity_id=entity_id,
            action="consent_withdrawn",
            details={"scope": consent.scope, "consent_id": consent.pk},
        )
    return consent


@transaction.atomic
def review_claim(
    claim_id, actor, *, outcome, evidence, method, scope, limitations="", valid_until=None
):
    require_staff_permission(actor, "review_claim")
    if evidence is not None:
        require_staff_permission(actor, "view_private_evidence")
    claim = Claim.objects.select_for_update().get(pk=claim_id)
    review = VerificationRecord.objects.create(
        claim=claim,
        evidence=evidence,
        reviewer=actor,
        method=method,
        outcome=outcome,
        scope=scope,
        limitations=limitations,
        valid_until=valid_until,
    )
    claim.status = outcome
    claim.reviewed_at = review.reviewed_at
    # Do not auto-publish evidence, reviewer identities, or private review notes.
    if outcome in {Claim.Status.REVIEWED, Claim.Status.VERIFIED}:
        if not claim.public_summary.strip():
            raise ValidationError(
                "Provide a separately reviewed public summary before verification."
            )
    claim.full_clean()
    claim.save(update_fields=["status", "reviewed_at"])
    AuditLog.objects.create(
        actor=actor,
        entity=claim.entity,
        action="claim_reviewed",
        details={"claim_id": claim.pk, "outcome": outcome},
    )
    return review
