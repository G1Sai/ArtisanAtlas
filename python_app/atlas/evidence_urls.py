from django.urls import path

from . import evidence_views

urlpatterns = [
    path(
        "staff/evidence/<uuid:entity_id>/upload/",
        evidence_views.evidence_upload,
        name="evidence_upload",
    ),
    path(
        "staff/evidence/<int:document_id>/download/",
        evidence_views.evidence_download,
        name="evidence_download",
    ),
]
