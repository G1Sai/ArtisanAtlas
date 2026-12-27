from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.html import format_html

from .models import AuditLog, Claim, Entity, Passport, Relationship
from .services import transition


@admin.register(Entity)
class EntityAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "category", "consent", "updated_at")
    list_filter = ("kind", "category", "consent")
    search_fields = ("name", "passport__public_id")
    readonly_fields = ("created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Passport)
class PassportAdmin(admin.ModelAdmin):
    list_display = ("public_id", "entity", "status", "issued_at", "qr_link")
    list_filter = ("status", "entity__kind")
    search_fields = ("public_id", "entity__name")
    autocomplete_fields = ("entity",)
    readonly_fields = ("public_id", "status", "issued_at", "updated_at", "qr_link")
    actions = ("issue", "withdraw")

    def get_readonly_fields(self, request, obj=None):
        return (*self.readonly_fields, "entity") if obj else self.readonly_fields

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="QR download")
    def qr_link(self, obj):
        if obj and obj.pk and obj.status == Passport.Status.PUBLISHED:
            return format_html('<a href="{}">SVG</a>', reverse("qr", args=[obj.public_id]))
        return "Issue first"

    def _transition(self, request, queryset, publish):
        for p in queryset:
            try:
                transition(p.pk, request.user, publish)
            except (ValidationError, PermissionError) as exc:
                self.message_user(request, str(exc), messages.ERROR)
            else:
                self.message_user(request, f"{p.public_id}: updated", messages.SUCCESS)

    @admin.action(description="Issue selected passports", permissions=["change"])
    def issue(self, request, queryset):
        self._transition(request, queryset, True)

    @admin.action(description="Withdraw selected passports", permissions=["change"])
    def withdraw(self, request, queryset):
        self._transition(request, queryset, False)


@admin.register(Relationship)
class RelationshipAdmin(admin.ModelAdmin):
    list_display = ("source", "kind", "target", "published")
    list_filter = ("kind", "published")
    autocomplete_fields = ("source", "target")
    search_fields = ("source__name", "target__name", "role")


@admin.register(Claim)
class ClaimAdmin(admin.ModelAdmin):
    list_display = ("entity", "text", "status", "published")
    list_filter = ("status", "published")
    autocomplete_fields = ("entity",)
    search_fields = ("text", "entity__name")


@admin.register(AuditLog)
class AuditAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "passport", "action")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
