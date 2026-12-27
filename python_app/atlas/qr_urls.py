"""Include these routes ahead of legacy QR paths in the main URLconf."""
from django.urls import path

from . import qr_views

urlpatterns = [
    path("admin-qr/bulk/", qr_views.qr_bulk, name="qr-bulk"),
    path("admin-qr/<str:public_id>/", qr_views.qr_asset, name="qr"),
]
