from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import AuditLog, Kind, Passport


@transaction.atomic
def transition(passport_id, actor, publish):
    if not actor.is_active or not actor.is_staff or not actor.has_perm("atlas.change_passport"):
        raise PermissionError("Passport issuance permission required")
    p = Passport.objects.select_for_update().select_related("entity").get(pk=passport_id)
    if publish:
        if p.status == Passport.Status.WITHDRAWN:
            raise ValidationError("A withdrawn passport cannot be republished.")
        p.entity.full_clean()
        if p.entity.kind in (Kind.ARTISAN, Kind.FARMER) and not p.entity.consent:
            raise ValidationError("Recorded publication consent is required.")
        if p.status == Passport.Status.PUBLISHED:
            return p
        p.status = Passport.Status.PUBLISHED
        p.issued_at = p.issued_at or timezone.now()
    else:
        if p.status == Passport.Status.WITHDRAWN:
            return p
        p.status = Passport.Status.WITHDRAWN
    p.save(update_fields=["status", "issued_at", "updated_at"])
    AuditLog.objects.create(actor=actor, passport=p, action="issue" if publish else "withdraw")
    return p
