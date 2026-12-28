"""Private, explicitly permissioned and MFA-gated institutional CRM admin."""

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import path

from atlas.security_policy import staff_has_permission

from .csv_io import FIELDS, export_records, import_records
from .models import Campaign, ContactHistory, CRMEvent, Prospect, Suppression


class PrivateAdmin(admin.ModelAdmin):
    def allowed(self, request, verb):
        return staff_has_permission(request.user, f"founding_network.{verb}_{self.opts.model_name}")

    def has_module_permission(self, request):
        return self.allowed(request, "view")

    def has_view_permission(self, request, obj=None):
        return self.allowed(request, "view")

    def has_add_permission(self, request):
        return self.allowed(request, "add")

    def has_change_permission(self, request, obj=None):
        return self.allowed(request, "view") and self.allowed(request, "change")

    def has_delete_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs if self.has_view_permission(request) else qs.none()

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        CRMEvent.objects.create(
            actor=request.user,
            prospect=obj if isinstance(obj, Prospect) else getattr(obj, "prospect", None),
            action=("change_" if change else "add_") + self.opts.model_name,
        )


class ImportForm(forms.Form):
    csv_file = forms.FileField(label="UTF-8 CSV (maximum 2 MiB, 2,000 rows)")


@admin.register(Prospect)
class ProspectAdmin(PrivateAdmin):
    list_display = (
        "institution_name",
        "state",
        "district",
        "institution_type",
        "status",
        "score",
        "owner",
        "verified_on",
        "next_action_on",
    )
    search_fields = (
        "institution_name",
        "district",
        "city_or_village",
        "categories",
        "gi_product",
        "cluster",
        "registration_identifier",
        "public_email",
    )
    list_filter = ("status", "state", "institution_type", "verified_on", "owner")
    list_per_page = 50
    readonly_fields = ("name_key", "location_key", "registration_key", "created_at", "updated_at")
    actions = ("export_private_csv",)
    change_list_template = "admin/founding_network/prospect/change_list.html"

    def get_urls(self):
        return [
            path(
                "import-csv/",
                self.admin_site.admin_view(self.import_view),
                name="founding_network_prospect_import",
            ),
        ] + super().get_urls()

    def can_import(self, request):
        return all(
            staff_has_permission(request.user, "founding_network." + code)
            for code in ("view_prospect", "add_prospect", "import_prospect")
        )

    def changelist_view(self, request, extra_context=None):
        stats = []
        if self.has_view_permission(request):
            records = self.get_queryset(request)
            qualified = [
                Prospect.Status.READY,
                Prospect.Status.CONTACTED,
                Prospect.Status.REPLIED,
                Prospect.Status.MEETING,
                Prospect.Status.PILOT,
                Prospect.Status.PARTNER,
            ]
            counts = records.aggregate(
                discovered=Count("pk"),
                verified=Count("pk", filter=Q(verified_on__isnull=False)),
                qualified=Count("pk", filter=Q(status__in=qualified)),
                meetings=Count("pk", filter=Q(status=Prospect.Status.MEETING)),
                partners=Count("pk", filter=Q(status=Prospect.Status.PARTNER)),
                suppressed=Count("pk", filter=Q(status=Prospect.Status.SUPPRESSED)),
            )
            stats = [
                ("Discovered institutions", counts["discovered"]),
                ("Verified source/date", counts["verified"]),
                ("Qualified or later (current status)", counts["qualified"]),
                ("Meeting stage (current status)", counts["meetings"]),
                ("Partners (current status)", counts["partners"]),
                ("Institutional do-not-contact status", counts["suppressed"]),
            ]
            if staff_has_permission(request.user, "founding_network.view_contacthistory"):
                history = ContactHistory.objects.filter(prospect__in=records)
                interactions = history.aggregate(
                    outbound=Count("pk", filter=Q(direction=ContactHistory.Direction.OUTBOUND)),
                    inbound=Count("pk", filter=Q(direction=ContactHistory.Direction.INBOUND)),
                )
                stats += [
                    (
                        "Outbound contacts recorded",
                        interactions["outbound"] if interactions["outbound"] else "Not recorded",
                    ),
                    (
                        "Inbound replies/contacts recorded",
                        interactions["inbound"] if interactions["inbound"] else "Not recorded",
                    ),
                ]
            if staff_has_permission(request.user, "founding_network.view_suppression"):
                opt_outs = records.filter(suppressions__isnull=False).distinct().count()
                stats.append(("Institutions with recorded suppression (any scope)", opt_outs))
        return super().changelist_view(
            request,
            extra_context={
                **(extra_context or {}),
                "can_import_crm": self.can_import(request),
                "crm_stats": stats,
            },
        )

    def import_view(self, request):
        if not self.can_import(request):
            raise PermissionDenied
        if request.method == "POST":
            form = ImportForm(request.POST, request.FILES)
            if form.is_valid():
                try:
                    created, skipped = import_records(request.user, form.cleaned_data["csv_file"])
                except ValidationError as exc:
                    form.add_error(None, exc)
                else:
                    messages.success(
                        request,
                        f"Created {created}; skipped {skipped} duplicates; no messages sent.",
                    )
                    return redirect("admin:founding_network_prospect_changelist")
        else:
            form = ImportForm()
        return render(
            request,
            "admin/founding_network/prospect/import.html",
            {
                **self.admin_site.each_context(request),
                "form": form,
                "title": "Import private prospect CSV",
                "columns": ",".join(FIELDS),
            },
        )

    def has_export_permission(self, request):
        return self.has_view_permission(request) and staff_has_permission(
            request.user, "founding_network.export_prospect"
        )

    @admin.action(description="Export selected prospects (private CSV)", permissions=["export"])
    def export_private_csv(self, request, queryset):
        try:
            content = export_records(request.user, queryset)
        except ValidationError as exc:
            self.message_user(request, str(exc), messages.ERROR)
            return None
        response = HttpResponse(content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="private-prospects.csv"'
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["X-Robots-Tag"] = "noindex, noarchive"
        return response

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "owner":
            kwargs["queryset"] = db_field.remote_field.model.objects.filter(
                is_staff=True, is_active=True
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if "status" in form.base_fields and not staff_has_permission(
            request.user, "founding_network.manage_suppression"
        ):
            form.base_fields["status"].choices = [
                (key, label)
                for key, label in Prospect.Status.choices
                if key != Prospect.Status.SUPPRESSED or (obj and obj.status == key)
            ]
        return form


@admin.register(Campaign)
class CampaignAdmin(PrivateAdmin):
    list_display = ("name", "active", "start_date", "end_date")
    search_fields = ("name", "purpose")


class AppendOnlyAdmin(PrivateAdmin):
    readonly_fields = ("recorded_by",)

    def has_add_permission(self, request):
        return super().has_add_permission(request) and staff_has_permission(
            request.user, "founding_network.view_prospect"
        )

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        related = db_field.remote_field.model
        if related._meta.app_label == "founding_network":
            permission = f"founding_network.view_{related._meta.model_name}"
            if not staff_has_permission(request.user, permission):
                kwargs["queryset"] = related.objects.none()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def has_change_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.recorded_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(ContactHistory)
class ContactAdmin(AppendOnlyAdmin):
    list_display = ("prospect", "direction", "channel", "occurred_at", "outcome", "follow_up_on")
    search_fields = ("prospect__institution_name", "summary", "outcome")
    list_filter = ("direction", "channel", "campaign")


@admin.register(Suppression)
class SuppressionAdmin(AppendOnlyAdmin):
    list_display = ("prospect", "scope", "recorded_at", "recorded_by")
    search_fields = ("prospect__institution_name", "address_key")
    readonly_fields = ("recorded_by", "address_key", "recorded_at")

    def has_add_permission(self, request):
        return super().has_add_permission(request) and staff_has_permission(
            request.user, "founding_network.manage_suppression"
        )


@admin.register(CRMEvent)
class CRMEventAdmin(PrivateAdmin):
    list_display = ("actor", "action", "prospect", "count", "occurred_at")
    list_filter = ("action",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
