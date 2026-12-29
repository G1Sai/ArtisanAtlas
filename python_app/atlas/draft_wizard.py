"""Guided, idempotent creation of a private passport draft."""

import uuid
from urllib.parse import urlencode

from django import forms
from django.apps import apps
from django.conf import settings
from django.contrib import admin, messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods

from .models import AuditLog, ConsentRecord, Entity, Kind, Passport, validate_required_attributes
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
                return redirect("admin:complete_passport", passport.pk)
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


# These are navigation helpers, not shortcuts around the corresponding admin
# forms. Their normal permissions, validation and transaction guards still apply.
RECORD_TYPES = {
    Kind.PRODUCT: "product",
    Kind.PRODUCT_BATCH: "productbatch",
    Kind.ARTISAN: "producerprofile",
    Kind.FARMER: "producerprofile",
    Kind.MATERIAL: "material",
    Kind.MATERIAL_BATCH: "materialbatch",
    Kind.SUPPLIER: "supplierprofile",
    Kind.VILLAGE: "location",
    Kind.FARM: "location",
    Kind.FACILITY: "location",
    Kind.LOCATION: "location",
    Kind.CRAFT: "craft",
    Kind.HERITAGE: "craft",
    Kind.GI: "giregistration",
    Kind.COLLECTIVE: "organisation",
    Kind.BUSINESS: "organisation",
    Kind.ORGANISATION: "organisation",
}


def _admin_add(model, **params):
    return reverse(f"admin:atlas_{model}_add") + "?" + urlencode(params)


@never_cache
@require_GET
def complete_draft(request, passport_id):
    for permission in ("atlas.view_entity", "atlas.view_passport"):
        require_staff_permission(request.user, permission)
    passport = get_object_or_404(
        Passport.objects.select_related("entity", "entity__category_definition"),
        pk=passport_id,
    )
    entity = passport.entity

    def allowed(code):
        return staff_has_permission(request.user, f"atlas.{code}")

    editable = passport.status in (Passport.Status.DRAFT, Passport.Status.SUSPENDED)
    links = []
    if editable:
        if allowed("change_entity"):
            links.append(
                (
                    "Edit entity and publication settings",
                    reverse("admin:atlas_entity_change", args=[entity.pk]),
                )
            )
        model = RECORD_TYPES.get(entity.kind)
        if model and (allowed(f"add_{model}") or allowed(f"change_{model}")):
            record_exists = apps.get_model("atlas", model).objects.filter(pk=entity.pk).exists()
            if not record_exists and allowed(f"add_{model}"):
                links.append(("Add type-specific record", _admin_add(model, entity=entity.pk)))
            elif record_exists and allowed(f"change_{model}"):
                links.append(
                    (
                        "Edit type-specific record",
                        reverse(f"admin:atlas_{model}_change", args=[entity.pk]),
                    )
                )
        if allowed("add_attributevalue") and entity.category_definition_id:
            links.append(("Add category attribute", _admin_add("attributevalue", entity=entity.pk)))
        if allowed("add_relationship"):
            links.append(("Link related record", _admin_add("relationship", source=entity.pk)))
        if allowed("add_claim"):
            links.append(("Record supporting claim", _admin_add("claim", entity=entity.pk)))
        if allowed("add_consentrecord") and allowed("manage_consent"):
            links.append(("Record scoped consent", _admin_add("consentrecord", subject=entity.pk)))
        if settings.ATLAS_EVIDENCE_ENABLED and allowed("add_evidencedocument"):
            links.append(
                ("Upload private supporting evidence", reverse("evidence_upload", args=[entity.pk]))
            )

    # Evaluate the same required-category and identity gates used by issuance.
    # No private document metadata, grantor names or consent evidence is rendered.
    required_attributes = True
    try:
        validate_required_attributes(entity)
    except ValidationError:
        required_attributes = False
    active_identity = (
        not entity.needs_consent
        or ConsentRecord.objects.active("identity").filter(subject=entity).exists()
    )
    description_consent = not entity.needs_consent or (
        active_identity
        and ConsentRecord.objects.active("description").filter(subject=entity).exists()
    )
    checks = [
        ("Required category attributes complete", required_attributes),
        ("Publication permission enabled", entity.publication_allowed),
        ("Identity consent satisfied (where required)", active_identity),
    ]
    # Bounded operational summaries, not a public projection of private records.
    # A data-entry user without view permission sees no relationship or claim data.
    related = []
    if allowed("view_relationship"):
        related = list(entity.outgoing.select_related("target").order_by("pk")[:20])
    response = render(
        request,
        "staff/complete_wizard.html",
        {
            **admin.site.each_context(request),
            "title": "Complete passport draft",
            "passport": passport,
            "entity": entity,
            "links": links,
            "checks": checks,
            "editable": editable,
            "show_identity": active_identity,
            "show_description": description_consent,
            "related": related,
            "can_view_related": allowed("view_relationship"),
            "can_review": allowed("review_passport"),
            "can_issue": allowed("issue_passport"),
            "passport_admin": reverse("admin:atlas_passport_change", args=[passport.pk]),
            "passport_list": reverse("admin:atlas_passport_changelist"),
        },
    )
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
