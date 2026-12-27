"""Mount only on the dedicated first-account endpoint."""

from django.urls import path

from . import bootstrap

urlpatterns = [
    path("", bootstrap.start, name="atlas-bootstrap-start"),
    path("confirm/", bootstrap.confirm, name="atlas-bootstrap-confirm"),
]
