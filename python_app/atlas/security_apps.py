"""AppConfig entry point (must not import models before app loading)."""

from django.contrib.admin.apps import AdminConfig


class AtlasAdminConfig(AdminConfig):
    default_site = "atlas.security_admin.AtlasOTPAdminSite"
