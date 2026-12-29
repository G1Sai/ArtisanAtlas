"""Django's admin with mandatory registered-device verification."""

from django.contrib.admin import AdminSite
from django.db.models import Count
from django.template import engines
from django.urls import path
from django_otp.admin import OTPAdminSite

from .models import Claim, Entity, Passport

_INDEX_TEMPLATE = """
{% extends "admin/index.html" %}
{% block content %}
{% if atlas_can_start %}<p><a class="button" href="{% url 'admin:start_passport' %}">Start a passport draft</a></p>{% endif %}
{% if atlas_stats %}
<section aria-labelledby="atlas-dashboard-heading" class="module">
<h2 id="atlas-dashboard-heading">Operational overview</h2>
<ul>{% for label, count in atlas_stats %}<li>{{ label }}: <strong>{{ count }}</strong></li>{% endfor %}</ul>
</section>
{% endif %}
{{ block.super }}
{% endblock %}
"""


class AtlasOTPAdminSite(OTPAdminSite):
    # Keep existing reverse("admin:...") route names.
    def __init__(self, name="admin"):
        super().__init__(name)

    def get_urls(self):
        from .draft_wizard import complete_draft, start_draft

        return [
            path("start-passport/", start_draft, name="start_passport"),
            path("complete-passport/<int:passport_id>/", complete_draft, name="complete_passport"),
        ] + super().get_urls()

    def has_permission(self, request):
        verified = getattr(request.user, "is_verified", None)
        return bool(AdminSite.has_permission(self, request) and callable(verified) and verified())

    def index(self, request, extra_context=None):
        from .draft_wizard import can_start

        stats = []
        if self.has_permission(request):
            if request.user.has_perm("atlas.view_entity"):
                stats.append(("All entity records", Entity.objects.count()))
            if request.user.has_perm("atlas.view_passport"):
                counts = dict(
                    Passport.objects.values("status")
                    .annotate(count=Count("pk"))
                    .values_list("status", "count")
                )
                stats.extend(
                    (label, counts.get(code, 0)) for code, label in Passport.Status.choices
                )
            if request.user.has_perm("atlas.view_claim"):
                stats.append(
                    (
                        "Pending claim reviews",
                        Claim.objects.filter(status=Claim.Status.PENDING).count(),
                    )
                )
        response = super().index(
            request,
            extra_context={
                **(extra_context or {}),
                "atlas_stats": stats,
                "atlas_can_start": can_start(request.user),
            },
        )
        response.template_name = engines["django"].from_string(_INDEX_TEMPLATE)
        return response
