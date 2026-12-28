"""Guided, idempotent creation of a private passport draft."""

import uuid

from django import forms
from django.contrib import admin, messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .models import AuditLog, Entity, Passport
from .security_policy import require_staff_permission, staff_has_permission

SALT = "atlas.draft-wizard.v1"
REQUIRED = ("atlas.add_entity", "atlas.add_passport", "atlas.view_entity", "atlas.view_passport")


def can_start(user):
    return all(staff_has_permission(user, permission) for permission in REQUIRED)


class DraftForm(forms.ModelForm):
    token = forms.CharField(widget=forms.HiddenInput)

    class Meta:
        model = Entity
        fields = ("kind", "name", "category_definition", "description")
        labels = {"description": "Proposed public description (optional)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["category_definition"]
        field.queryset = field.queryset.filter(active=True)
        self.instance.publication_allowed = False


def _new_token(user):
    return signing.dumps({"user": str(user.pk), "id": str(uuid.uuid4())}, salt=SALT)


def _draft_id(token, user):
    try:
        payload = signing.loads(token, salt=SALT, max_age=3600)
        if payload["user"] != str(user.pk):
            raise ValueError
        return uuid.UUID(payload["id"])
    except (signing.BadSignature, KeyError, TypeError, ValueError) as exc:
        raise ValidationError(
            "This draft form expired or is invalid. Reload and try again."
        ) from exc


def _create(form, user, entity_id):
    # The form identifier is random, signed and bound to the user. Retried
    # submissions recover exactly the same draft, not a second passport.
    with transaction.atomic():
        existing = Passport.objects.filter(entity_id=entity_id).first()
        if existing:
            return existing
        entity = form.save(commit=False)
        entity.id = entity_id
        entity.publication_allowed = False
        entity.save(force_insert=True)
        passport = Passport.objects.create(entity=entity)
        AuditLog.objects.create(
            actor=user,
            entity=entity,
            passport=passport,
            action="draft_created",
            details={"source": "guided_draft"},
        )
        return passport


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def start_draft(request):
    for permission in REQUIRED:
        require_staff_permission(request.user, permission)
    if request.method == "POST":
        form = DraftForm(request.POST)
        if form.is_valid():
            try:
                entity_id = _draft_id(form.cleaned_data["token"], request.user)
                try:
                    passport = _create(form, request.user, entity_id)
                except (IntegrityError, ValidationError):
                    # A concurrent retry may have committed while we were
                    # inserting. No partial records survive the transaction.
                    passport = Passport.objects.filter(entity_id=entity_id).first()
                    if passport is None:
                        raise
            except (ValidationError, IntegrityError):
                form.add_error(
                    None, "The draft could not be saved. Please check the details and retry."
                )
            else:
                messages.success(request, "Draft saved. Complete its details before review.")
                return redirect("admin:atlas_passport_change", passport.pk)
    else:
        form = DraftForm(initial={"token": _new_token(request.user)})
    return render(
        request,
        "staff/draft_wizard.html",
        {
            **admin.site.each_context(request),
            "title": "Start a passport draft",
            "form": form,
            "cancel_url": reverse("admin:index"),
        },
    )
