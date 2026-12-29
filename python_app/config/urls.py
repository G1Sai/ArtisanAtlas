from django.contrib import admin
from django.urls import include, path

from atlas.assistant_drafts import assistant_drafts

urlpatterns = [
    path("staff/assistant-drafts/v1/", assistant_drafts, name="assistant_drafts"),
    path("admin/", admin.site.urls),
    path("admin-setup/", include("atlas.bootstrap_urls")),
    path("", include("atlas.evidence_urls")),
    path("", include("atlas.urls")),
]
admin.site.site_header = "Artisan Atlas administration"
admin.site.site_title = "Artisan Atlas"
