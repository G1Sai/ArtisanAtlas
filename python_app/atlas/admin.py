"""Permission-aware operational admin; public changes use guarded workflows."""

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template import engines
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    AssistantDraftAccess,
    AttributeDefinition,
    AttributeValue,
    AuditLog,
    Category,
    Claim,
    ConsentRecord,
    Craft,
    Entity,
    EventInput,
    EventOutput,
    EvidenceDocument,
    GIRegistration,
    Location,
    Material,
    MaterialBatch,
    Organisation,
    Passport,
    PassportIssuance,
    PassportVersion,
    ProducerProfile,
    Product,
    ProductBatch,
    ProvenanceEvent,
    PublicEnquiry,
    Relationship,
    SupplierProfile,
    VerificationRecord,
)
from .qr_exports import MAX_BULK
from .security_policy import require_staff_permission, staff_has_permission
from .services import change_status, review_claim, withdraw_consent
from .views import visible

EDITABLE_STATES = (Passport.Status.DRAFT, Passport.Status.SUSPENDED)


def editable_entity(entity_id):
    return (
        not Passport.objects.filter(entity_id=entity_id)
        .exclude(status__in=EDITABLE_STATES)
        .exists()
    )


def guard_draft_entity(entity_id):
    if entity_id:
        # The admin wraps POST in a transaction. Lock in the same order as
        # issuance, so an item cannot be edited concurrently after approval.
        Entity.objects.select_for_update().get(pk=entity_id)
        if not editable_entity(entity_id):
            raise ValidationError(
                "This entity is under review, published or withdrawn. Suspend a published "
                "passport through the authorised workflow before editing and re-review it."
            )


def permitted(request, code):
    return staff_has_permission(request.user, f"atlas.{code}")


def require(request, code):
    require_staff_permission(request.user, f"atlas.{code}")


def audit(request, entity_id, action, details):
    AuditLog.objects.create(actor=request.user, entity_id=entity_id, action=action, details=details)


class EntityDraftForm(forms.ModelForm):
    def clean(self):
        cleaned = super().clean()
        if self.instance._meta.model is Entity:
            if not self.instance._state.adding:
                guard_draft_entity(self.instance.pk)
        else:
            entity = cleaned.get("entity")
            guard_draft_entity(entity.pk if entity else self.instance.entity_id)
        return cleaned


class NoDeleteAdmin(admin.ModelAdmin):
    list_per_page = 50

    def has_delete_permission(self, request, obj=None):
        return False


class ReadonlyHistoryAdmin(NoDeleteAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)


class EntityDraftAdmin(NoDeleteAdmin):
    form = EntityDraftForm

    def has_change_permission(self, request, obj=None):
        if obj:
            entity_id = obj.pk if isinstance(obj, Entity) else obj.entity_id
            if not editable_entity(entity_id):
                return False
        return super().has_change_permission(request, obj)


@admin.register(Entity)
class EntityAdmin(EntityDraftAdmin):
    list_display = ("name", "kind", "category_definition", "publication_allowed", "updated_at")
    list_filter = ("kind", "category_definition", "publication_allowed", "consent_required")
    search_fields = ("name", "passport__public_id")
    autocomplete_fields = ("category_definition",)

    def get_readonly_fields(self, request, obj=None):
        # Legacy consent/JSON never enable publication; use structured records.
        fields = ["created_at", "updated_at", "attributes", "consent"]
        if not permitted(request, "manage_consent"):
            fields.extend(("consent_required", "publication_allowed"))
        if obj:
            fields.append("kind")
            if settings.ATLAS_EVIDENCE_ENABLED and all(
                permitted(request, p) for p in ("add_evidencedocument", "view_entity")
            ):
                fields.append("upload_private_evidence")
        return fields

    @admin.display(description="Private evidence")
    def upload_private_evidence(self, obj):
        return format_html(
            '<a href="{}">Upload supporting evidence</a>', reverse("evidence_upload", args=[obj.pk])
        )


class CatalogForm(forms.ModelForm):
    def clean(self):
        cleaned = super().clean()
        if isinstance(self.instance, Category):
            category_id = self.instance.pk
        else:
            category = cleaned.get("category")
            category_id = category.pk if category else self.instance.category_id
        if category_id:
            for entity_id in (
                Entity.objects.filter(category_definition_id=category_id)
                .order_by("pk")
                .values_list("pk", flat=True)
            ):
                guard_draft_entity(entity_id)
        return cleaned


class CatalogAdmin(NoDeleteAdmin):
    form = CatalogForm

    def _catalogue_editor(self, request):
        return (
            request.user.is_superuser
            or request.user.groups.filter(name="Atlas Administrator").exists()
        )

    def has_add_permission(self, request):
        return self._catalogue_editor(request) and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return self._catalogue_editor(request) and super().has_change_permission(request, obj)


@admin.register(Category)
class CategoryAdmin(CatalogAdmin):
    list_display = ("name", "slug", "active")
    list_filter = ("active",)
    search_fields = ("name", "slug")

    def get_readonly_fields(self, request, obj=None):
        return ("slug",) if obj else ()


@admin.register(AttributeDefinition)
class AttributeDefinitionAdmin(CatalogAdmin):
    list_display = ("category", "key", "label", "field_type", "required", "public", "active")
    list_filter = ("category", "field_type", "required", "public", "active")
    search_fields = ("key", "label", "category__name")
    autocomplete_fields = ("category",)

    def get_readonly_fields(self, request, obj=None):
        return ("category", "key", "field_type") if obj else ()


@admin.register(AttributeValue)
class AttributeValueAdmin(EntityDraftAdmin):
    list_display = ("entity", "definition", "public")
    list_filter = ("definition__category", "public")
    search_fields = ("entity__name", "definition__key")
    autocomplete_fields = ("entity", "definition", "reference")

    def get_readonly_fields(self, request, obj=None):
        return ("entity", "definition") if obj else ()


@admin.register(Passport)
class PassportAdmin(EntityDraftAdmin):
    list_display = ("public_id", "entity", "status", "issued_at", "qr_link")
    list_filter = ("status", "entity__kind")
    search_fields = ("public_id", "entity__name")
    autocomplete_fields = ("entity",)
    readonly_fields = (
        "public_id",
        "status",
        "issued_at",
        "updated_at",
        "responsible_administrator",
        "qr_link",
    )
    actions = ("prepare_qr_export", "submit_review", "issue", "suspend", "withdraw")

    def get_readonly_fields(self, request, obj=None):
        return (
            (*self.readonly_fields, "entity", "guided_completion") if obj else self.readonly_fields
        )

    @admin.display(description="Guided completion")
    def guided_completion(self, obj):
        return format_html(
            ' <a href="{}">Complete and preview passport</a>',
            reverse("admin:complete_passport", args=[obj.pk]),
        )

    @admin.display(description="QR download")
    def qr_link(self, obj):
        if obj and obj.pk and obj.status == Passport.Status.PUBLISHED:
            return format_html('<a href="{}">SVG</a>', reverse("qr", args=[obj.public_id]))
        return "Issue first"

    def has_export_permission(self, request):
        return permitted(request, "view_passport") and permitted(request, "export_passport")

    @admin.action(description="Prepare QR / print label export", permissions=["export"])
    def prepare_qr_export(self, request, queryset):
        require(request, "view_passport")
        require(request, "export_passport")
        ids = list(
            queryset.order_by("public_id").values_list("public_id", flat=True)[: MAX_BULK + 1]
        )
        if not 1 <= len(ids) <= MAX_BULK:
            self.message_user(request, f"Select 1–{MAX_BULK} passports.", messages.ERROR)
            return None
        eligible = set(visible().filter(public_id__in=ids).values_list("public_id", flat=True))
        if eligible != set(ids):
            self.message_user(
                request,
                "The full selection must be issued and currently visible. No export was prepared.",
                messages.ERROR,
            )
            return None
        # The existing POST-only endpoint repeats permission, consent, status,
        # dimensions and selection checks at download time.
        response = TemplateResponse(
            request,
            "staff/qr_bulk_prepare.html",
            {
                **self.admin_site.each_context(request),
                "title": "Prepare QR / print label export",
                "public_ids": ids,
                "export_url": reverse("qr-bulk"),
                "cancel_url": reverse("admin:atlas_passport_changelist"),
            },
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response

    def has_review_permission(self, request):
        return permitted(request, "review_passport")

    def has_issue_permission(self, request):
        return permitted(request, "issue_passport")

    def has_suspend_permission(self, request):
        return permitted(request, "suspend_passport")

    def has_withdraw_permission(self, request):
        return permitted(request, "withdraw_passport")

    def _transition(self, request, queryset, code, status):
        require(request, code)
        for passport in queryset:
            try:
                change_status(passport.pk, request.user, status)
            except ValidationError as exc:
                self.message_user(request, "; ".join(exc.messages), messages.ERROR)
            else:
                self.message_user(request, f"{passport.public_id}: {status}", messages.SUCCESS)

    @admin.action(description="Submit for recorded review", permissions=["review"])
    def submit_review(self, request, queryset):
        self._transition(request, queryset, "review_passport", Passport.Status.UNDER_REVIEW)

    @admin.action(description="Issue reviewed passports", permissions=["issue"])
    def issue(self, request, queryset):
        self._transition(request, queryset, "issue_passport", Passport.Status.PUBLISHED)

    @admin.action(description="Suspend selected passports", permissions=["suspend"])
    def suspend(self, request, queryset):
        self._transition(request, queryset, "suspend_passport", Passport.Status.SUSPENDED)

    @admin.action(description="Permanently withdraw selected passports", permissions=["withdraw"])
    def withdraw(self, request, queryset):
        self._transition(request, queryset, "withdraw_passport", Passport.Status.WITHDRAWN)


class RelationshipForm(forms.ModelForm):
    def clean(self):
        cleaned = super().clean()
        if self.instance.pk:
            old = Relationship.objects.select_for_update().get(pk=self.instance.pk)
            if old.published:
                raise ValidationError(
                    "Unpublish this relationship through the approval workflow first."
                )
        return cleaned


@admin.register(Relationship)
class RelationshipAdmin(NoDeleteAdmin):
    form = RelationshipForm
    list_display = ("source", "kind", "target", "published")
    list_filter = ("kind", "published")
    autocomplete_fields = ("source", "target")
    search_fields = ("source__name", "target__name", "role")
    readonly_fields = ("published",)
    actions = ("publish_edges", "unpublish_edges")

    def has_change_permission(self, request, obj=None):
        return (obj is None or not obj.published) and super().has_change_permission(request, obj)

    def has_publish_permission(self, request):
        return permitted(request, "issue_passport")

    def _set_public(self, request, queryset, value):
        require(request, "issue_passport")
        for pk in queryset.values_list("pk", flat=True):
            try:
                with transaction.atomic():
                    edge = Relationship.objects.select_for_update().get(pk=pk)
                    if edge.published == value:
                        continue
                    if value:
                        if (
                            Passport.objects.publicly_visible("relationships")
                            .filter(entity_id__in=[edge.source_id, edge.target_id])
                            .count()
                            != 2
                        ):
                            raise ValidationError(
                                "Both entities must have visible passports and relationship scope."
                            )
                    edge.published = value
                    edge.save(update_fields=["published"])
                    audit(
                        request,
                        edge.source_id,
                        "relationship_publication",
                        {"relationship_id": edge.pk, "published": value},
                    )
            except ValidationError as exc:
                self.message_user(request, "; ".join(exc.messages), messages.ERROR)

    @admin.action(description="Publish reviewed relationships", permissions=["publish"])
    def publish_edges(self, request, queryset):
        self._set_public(request, queryset, True)

    @admin.action(description="Unpublish relationships", permissions=["publish"])
    def unpublish_edges(self, request, queryset):
        self._set_public(request, queryset, False)


class EntityRecordAdmin(EntityDraftAdmin):
    list_display = ("entity",)
    search_fields = ("entity__name", "entity__passport__public_id")
    autocomplete_fields = ("entity",)

    def get_readonly_fields(self, request, obj=None):
        return ("entity",) if obj else ()


admin.site.register(Product, EntityRecordAdmin)
admin.site.register(ProducerProfile, EntityRecordAdmin)
admin.site.register(Material, EntityRecordAdmin)
admin.site.register(SupplierProfile, EntityRecordAdmin)
admin.site.register(Location, EntityRecordAdmin)
admin.site.register(Craft, EntityRecordAdmin)
admin.site.register(GIRegistration, EntityRecordAdmin)
admin.site.register(Organisation, EntityRecordAdmin)


class BatchAdmin(EntityRecordAdmin):
    list_display = ("entity", "batch_number", "quantity", "unit")
    search_fields = (*EntityRecordAdmin.search_fields, "batch_number", "batch_namespace")


admin.site.register(ProductBatch, BatchAdmin)
admin.site.register(MaterialBatch, BatchAdmin)


@admin.register(ProvenanceEvent)
class ProvenanceEventAdmin(NoDeleteAdmin):
    list_display = ("id", "event_type", "occurred_at", "status", "published")
    list_filter = ("event_type", "status", "published", "basis")
    autocomplete_fields = ("facility",)
    search_fields = ("id", "external_reference", "facility__name")
    readonly_fields = ("status", "published", "idempotency_key", "recorded_by")
    actions = ("record_event", "publish_event", "unpublish_event")

    def has_change_permission(self, request, obj=None):
        return (
            obj is None or obj.status == ProvenanceEvent.Status.DRAFT
        ) and super().has_change_permission(request, obj)

    def has_publish_permission(self, request):
        return permitted(request, "issue_passport")

    def _change(self, request, queryset, operation):
        require(request, "issue_passport")
        for pk in queryset.values_list("pk", flat=True):
            try:
                with transaction.atomic():
                    event = ProvenanceEvent.objects.select_for_update().get(pk=pk)
                    if operation == "record":
                        if event.status == ProvenanceEvent.Status.RECORDED:
                            continue
                        event.recorded_by = request.user
                        event.status = ProvenanceEvent.Status.RECORDED
                    else:
                        event.published = operation == "publish"
                    event.save()
                    for entity_id in event.outputs.values_list("batch_id", flat=True).distinct():
                        audit(
                            request,
                            entity_id,
                            "provenance_event",
                            {"event_id": str(event.pk), "operation": operation},
                        )
            except ValidationError as exc:
                self.message_user(request, "; ".join(exc.messages), messages.ERROR)

    @admin.action(description="Record validated production events", permissions=["publish"])
    def record_event(self, request, queryset):
        self._change(request, queryset, "record")

    @admin.action(description="Publish recorded production events", permissions=["publish"])
    def publish_event(self, request, queryset):
        self._change(request, queryset, "publish")

    @admin.action(description="Unpublish production events", permissions=["publish"])
    def unpublish_event(self, request, queryset):
        self._change(request, queryset, "unpublish")


class EventParticipationAdmin(NoDeleteAdmin):
    list_display = ("event", "batch", "quantity", "unit")
    search_fields = ("event__id", "batch__name")
    autocomplete_fields = ("event", "batch")

    def has_change_permission(self, request, obj=None):
        return (
            obj is None or obj.event.status == ProvenanceEvent.Status.DRAFT
        ) and super().has_change_permission(request, obj)


admin.site.register(EventInput, EventParticipationAdmin)
admin.site.register(EventOutput, EventParticipationAdmin)


class ClaimForm(EntityDraftForm):
    def clean(self):
        cleaned = super().clean()
        if self.instance.pk:
            existing = Claim.objects.select_for_update().get(pk=self.instance.pk)
            if existing.published or existing.reviews.exists():
                raise ValidationError(
                    "A published or reviewed claim cannot be edited directly; record a new claim."
                )
        return cleaned


class ClaimReviewForm(forms.Form):
    outcome = forms.ChoiceField(choices=Claim.Status.choices)
    evidence = forms.ModelChoiceField(queryset=EvidenceDocument.objects.none(), required=False)
    method = forms.CharField(max_length=150)
    scope = forms.CharField(widget=forms.Textarea)
    limitations = forms.CharField(widget=forms.Textarea, required=False)
    valid_until = forms.DateTimeField(required=False)

    def __init__(self, *args, claim, allow_private, **kwargs):
        super().__init__(*args, **kwargs)
        if allow_private:
            self.fields["evidence"].queryset = EvidenceDocument.objects.filter(entity=claim.entity)


_REVIEW_TEMPLATE = """
{% extends "admin/base_site.html" %}
{% block content %}
<h1>Record claim review</h1><p>{{ claim }}</p>
<form method="post">{% csrf_token %}{{ form.as_p }}
<input type="submit" value="Record review"></form>
{% endblock %}
"""


@admin.register(Claim)
class ClaimAdmin(EntityDraftAdmin):
    form = ClaimForm
    list_display = ("entity", "text", "status", "published", "review_link")
    list_filter = ("status", "published")
    autocomplete_fields = ("entity",)
    search_fields = ("text", "entity__name")
    readonly_fields = ("status", "published", "reviewed_at")
    actions = ("publish_claims", "unpublish_claims")

    def has_change_permission(self, request, obj=None):
        return (
            obj is None or (not obj.published and not obj.reviews.exists())
        ) and super().has_change_permission(request, obj)

    def get_readonly_fields(self, request, obj=None):
        return (*self.readonly_fields, "entity") if obj else self.readonly_fields

    @admin.display(description="Review")
    def review_link(self, obj):
        if obj.pk:
            return format_html(
                '<a href="{}">Record review</a>', reverse("admin:atlas_claim_review", args=[obj.pk])
            )
        return "Save draft first"

    def get_list_display(self, request):
        columns = tuple(super().get_list_display(request))
        return (
            columns
            if permitted(request, "review_claim")
            else tuple(item for item in columns if item != "review_link")
        )

    def get_urls(self):
        return [
            path(
                "<path:object_id>/review-claim/",
                self.admin_site.admin_view(self.review_view),
                name="atlas_claim_review",
            )
        ] + super().get_urls()

    def review_view(self, request, object_id):
        require(request, "review_claim")
        claim = get_object_or_404(Claim, pk=object_id)
        if request.method not in ("GET", "POST"):
            raise PermissionDenied
        form = ClaimReviewForm(
            request.POST if request.method == "POST" else None,
            claim=claim,
            allow_private=permitted(request, "view_private_evidence"),
        )
        if request.method == "POST" and form.is_valid():
            try:
                review_claim(claim.pk, request.user, **form.cleaned_data)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                self.message_user(request, "Review recorded.", messages.SUCCESS)
                return HttpResponseRedirect(reverse("admin:atlas_claim_changelist"))
        template = engines["django"].from_string(_REVIEW_TEMPLATE)
        return TemplateResponse(
            request,
            template,
            {
                **self.admin_site.each_context(request),
                "title": "Record claim review",
                "form": form,
                "claim": claim,
                "opts": self.model._meta,
            },
        )

    def has_publish_permission(self, request):
        return permitted(request, "issue_passport")

    def _set_public(self, request, queryset, value):
        require(request, "issue_passport")
        for pk in queryset.values_list("pk", flat=True):
            try:
                with transaction.atomic():
                    claim = Claim.objects.select_for_update().select_related("entity").get(pk=pk)
                    if claim.published == value:
                        continue
                    if (
                        value
                        and not Passport.objects.publicly_visible("description")
                        .filter(entity_id=claim.entity_id)
                        .exists()
                    ):
                        raise ValidationError(
                            "The claim entity requires a visible passport and description scope."
                        )
                    claim.full_clean()
                    claim.published = value
                    claim.save(update_fields=["published"])
                    audit(
                        request,
                        claim.entity_id,
                        "claim_publication",
                        {"claim_id": claim.pk, "published": value},
                    )
            except ValidationError as exc:
                self.message_user(request, "; ".join(exc.messages), messages.ERROR)

    @admin.action(description="Publish selected claims", permissions=["publish"])
    def publish_claims(self, request, queryset):
        self._set_public(request, queryset, True)

    @admin.action(description="Unpublish selected claims", permissions=["publish"])
    def unpublish_claims(self, request, queryset):
        self._set_public(request, queryset, False)


@admin.register(ConsentRecord)
class ConsentAdmin(NoDeleteAdmin):
    list_display = ("subject", "scope", "valid_from", "valid_until", "withdrawn_at", "recorded_by")
    list_filter = ("scope", "withdrawn_at")
    search_fields = ("subject__name",)
    autocomplete_fields = ("subject",)
    actions = ("withdraw_grants",)

    def has_add_permission(self, request):
        return permitted(request, "manage_consent") and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return False

    def has_manage_permission(self, request):
        return permitted(request, "manage_consent")

    def get_readonly_fields(self, request, obj=None):
        if obj:
            return tuple(field.name for field in self.model._meta.fields)
        return ("recorded_by", "withdrawn_at")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "evidence" and not permitted(request, "view_private_evidence"):
            kwargs["queryset"] = EvidenceDocument.objects.none()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        require(request, "manage_consent")
        if change:
            raise PermissionDenied
        Entity.objects.select_for_update().get(pk=obj.subject_id)
        obj.recorded_by = request.user
        super().save_model(request, obj, form, change)
        audit(
            request, obj.subject_id, "consent_recorded", {"scope": obj.scope, "consent_id": obj.pk}
        )

    @admin.action(description="Withdraw selected consent grants", permissions=["manage"])
    def withdraw_grants(self, request, queryset):
        require(request, "manage_consent")
        for grant in queryset:
            try:
                withdraw_consent(grant.pk, request.user)
            except ValidationError as exc:
                self.message_user(request, "; ".join(exc.messages), messages.ERROR)


@admin.register(EvidenceDocument)
class EvidenceAdmin(ReadonlyHistoryAdmin):
    # Until trusted uploads are wired, do not let an operator fabricate metadata
    # or make a private storage key public through a checkbox.
    list_display = ("entity", "display_name", "content_type", "size_bytes", "created_at")
    list_filter = ("content_type",)
    search_fields = ("entity__name", "display_name")

    def get_list_display(self, request):
        fields = super().get_list_display(request)
        if settings.ATLAS_EVIDENCE_ENABLED and all(
            permitted(request, p)
            for p in ("view_evidencedocument", "view_private_evidence", "view_entity")
        ):
            return (*fields, "download_private_evidence")
        return fields

    @admin.display(description="Private document")
    def download_private_evidence(self, obj):
        return format_html(
            '<a href="{}">Download attachment</a>', reverse("evidence_download", args=[obj.pk])
        )

    def has_module_permission(self, request):
        return permitted(request, "view_private_evidence")

    def has_view_permission(self, request, obj=None):
        return permitted(request, "view_private_evidence")


@admin.register(VerificationRecord)
class VerificationAdmin(ReadonlyHistoryAdmin):
    list_display = ("claim", "outcome", "reviewer", "reviewed_at", "valid_until")
    list_filter = ("outcome",)
    search_fields = ("claim__text", "method")

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if not permitted(request, "view_private_evidence"):
            fields = tuple(field for field in fields if field not in {"evidence", "limitations"})
        return fields

    def get_exclude(self, request, obj=None):
        if not permitted(request, "view_private_evidence"):
            return ("evidence", "limitations")
        return ()


@admin.register(AuditLog)
class AuditAdmin(ReadonlyHistoryAdmin):
    list_display = ("created_at", "actor", "passport", "entity", "action")
    list_filter = ("action",)
    search_fields = ("passport__public_id", "entity__name", "actor__username")


@admin.register(PassportVersion)
class PassportVersionAdmin(ReadonlyHistoryAdmin):
    list_display = ("passport", "version", "created_at", "created_by")
    search_fields = ("passport__public_id",)


@admin.register(PassportIssuance)
class PassportIssuanceAdmin(ReadonlyHistoryAdmin):
    list_display = ("passport", "issued_at", "issued_by")
    search_fields = ("passport__public_id",)


@admin.register(AssistantDraftAccess)
class AssistantDraftAccessAdmin(NoDeleteAdmin):
    """Only the MFA-verified founder/superuser can enroll or revoke a key."""

    list_display = ("label", "id", "enabled", "created_at")
    fields = ("label", "public_key", "enabled", "id", "actor", "created_at")
    actions = None

    def _owner(self, request):
        return bool(request.user.is_superuser and self.admin_site.has_permission(request))

    def has_module_permission(self, request):
        return self._owner(request)

    def has_view_permission(self, request, obj=None):
        return self._owner(request)

    def has_add_permission(self, request):
        return self._owner(request)

    def has_change_permission(self, request, obj=None):
        return self._owner(request)

    def get_readonly_fields(self, request, obj=None):
        fields = ("id", "actor", "created_at")
        return fields + ("public_key",) if obj else fields

    def save_model(self, request, obj, form, change):
        if not self._owner(request):
            raise PermissionDenied
        with transaction.atomic():
            if change:
                current = AssistantDraftAccess.objects.select_for_update().get(pk=obj.pk)
                if current.public_key != obj.public_key or current.actor_id != obj.actor_id:
                    raise ValidationError("The credential identity is immutable.")
            else:
                obj.actor = get_user_model().objects.create_user(
                    username=f"atlas-assistant-{obj.pk.hex}",
                    password=None,
                    is_active=False,
                    is_staff=False,
                    is_superuser=False,
                )
            obj.full_clean()
            super().save_model(request, obj, form, change)
            AuditLog.objects.create(
                actor=request.user,
                action="assistant_access_changed",
                details={"credential": str(obj.pk), "enabled": obj.enabled},
            )


class EnquiryQueueFilter(admin.SimpleListFilter):
    title = "Work queue"
    parameter_name = "queue"

    def lookups(self, request, model_admin):
        return (
            ("active", "All open"),
            ("new", "New"),
            ("due", "Follow-ups due"),
            ("urgent", "Consent or correction requests"),
            ("closed", "Closed"),
        )

    def queryset(self, request, queryset):
        active = Q(status__in=PublicEnquiry.ACTIVE_STATUSES)
        if self.value() == "active":
            return queryset.filter(active)
        if self.value() == "new":
            return queryset.filter(status=PublicEnquiry.Status.NEW)
        if self.value() == "due":
            return queryset.filter(active, follow_up_on__lte=timezone.localdate())
        if self.value() == "urgent":
            return queryset.filter(
                active, purpose__in=(PublicEnquiry.Purpose.CONSENT, PublicEnquiry.Purpose.CORRECTION)
            )
        if self.value() == "closed":
            return queryset.filter(status=PublicEnquiry.Status.CLOSED)
        return queryset


@admin.register(PublicEnquiry)
class PublicEnquiryAdmin(admin.ModelAdmin):
    """Private submissions; only authorised MFA staff can update workflow metadata."""

    list_display = ("id", "purpose", "status", "follow_up_on", "created_at")
    list_filter = (EnquiryQueueFilter, "purpose", "status", "created_at")
    list_per_page = 50
    actions = None
    # Never display or search contact details in the list URL or dashboard.
    submitted_fields = (
        "id", "purpose", "name", "email", "message", "craft_region",
        "preferred_date", "party_size", "acknowledged_privacy", "created_at",
    )
    workflow_fields = ("status", "follow_up_on", "internal_note")
    fieldsets = (
        ("Follow-up", {"fields": workflow_fields}),
        ("Original enquiry (read-only)", {"fields": submitted_fields}),
    )
    readonly_fields = submitted_fields

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        return queryset.annotate(
            queue_priority=Case(
                When(status=PublicEnquiry.Status.CLOSED, then=Value(3)),
                When(
                    purpose__in=(PublicEnquiry.Purpose.CONSENT, PublicEnquiry.Purpose.CORRECTION),
                    then=Value(0),
                ),
                When(follow_up_on__lte=timezone.localdate(), then=Value(1)),
                When(status=PublicEnquiry.Status.NEW, then=Value(1)),
                default=Value(2),
                output_field=IntegerField(),
            )
        ).order_by("queue_priority", "created_at", "pk")

    def has_view_permission(self, request, obj=None):
        return staff_has_permission(request.user, "atlas.view_publicenquiry")

    def has_module_permission(self, request):
        return self.has_view_permission(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return self.has_view_permission(request, obj) and staff_has_permission(
            request.user, "atlas.change_publicenquiry"
        )

    def has_delete_permission(self, request, obj=None):
        return staff_has_permission(request.user, "atlas.delete_publicenquiry")

    def save_model(self, request, obj, form, change):
        if not change or not self.has_change_permission(request, obj):
            raise PermissionDenied
        # Update only explicitly editable workflow fields, even if someone submits
        # forged request keys or another operator changes the original record.
        changed_fields = [name for name in self.workflow_fields if name in form.changed_data]
        if not changed_fields:
            return
        with transaction.atomic():
            current = PublicEnquiry.objects.select_for_update().get(pk=obj.pk)
            old_status = current.status
            for field in changed_fields:
                setattr(current, field, getattr(obj, field))
            current.full_clean()
            current.save(update_fields=changed_fields)
            AuditLog.objects.create(
                actor=request.user,
                action="enquiry_workflow_changed",
                details={
                    "enquiry": str(current.pk),
                    "from_status": old_status,
                    "to_status": current.status,
                    "changed_fields": changed_fields,
                },
            )
