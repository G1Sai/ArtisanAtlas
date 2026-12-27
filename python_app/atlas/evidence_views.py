"""Staff-only evidence views; no public access or direct storage URLs."""

from io import BytesIO

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods

from .evidence_middleware import private_headers
from .evidence_storage import (
    MAX_REQUEST_BYTES,
    EvidenceNotFound,
    EvidenceUnavailable,
    private_storage,
    require_upload,
    upload_evidence,
    verified_download,
)
from .models import Entity


class EvidenceUploadForm(forms.Form):
    document = forms.FileField(
        label="Supporting evidence",
        help_text="UTF-8 plain text (.txt), or permitted static PDF; maximum 5 MiB.",
    )


def _unavailable():
    return private_headers(HttpResponse("Private evidence storage is unavailable.", status=503))


def _denied():
    return private_headers(HttpResponse("Insufficient privileges or MFA verification.", status=403))


def _missing():
    return private_headers(HttpResponse("Private evidence not found.", status=404))


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def evidence_upload(request, entity_id):
    try:
        require_upload(request.user)
        private_storage()
    except PermissionDenied:
        return _denied()
    except EvidenceUnavailable:
        return _unavailable()
    try:
        entity = Entity.objects.get(pk=entity_id)
    except Entity.DoesNotExist:
        return _missing()
    if request.method == "POST":
        supplied_length = request.META.get("CONTENT_LENGTH", "")
        if (
            not supplied_length.isascii()
            or not supplied_length.isdecimal()
            or len(supplied_length) > 10
            or not 0 < int(supplied_length) <= MAX_REQUEST_BYTES
        ):
            return private_headers(
                HttpResponse("Upload request exceeds the permitted size.", status=413)
            )
        form = EvidenceUploadForm(request.POST, request.FILES)
        if len(request.FILES) != 1 or len(request.FILES.getlist("document")) != 1:
            # Do not process additional fields or multiple files.
            form.add_error(None, "Select exactly one supporting document.")
        elif form.is_valid():
            try:
                upload_evidence(entity.pk, request.user, form.cleaned_data["document"])
            except ValidationError as exc:
                form.add_error("document", exc)
            except EvidenceNotFound:
                return _missing()
            except PermissionDenied:
                return _denied()
            except EvidenceUnavailable:
                return _unavailable()
            else:
                messages.success(request, "Private evidence stored. Publication is not enabled.")
                return redirect("admin:atlas_entity_change", entity.pk)
    else:
        form = EvidenceUploadForm()
    return render(
        request,
        "evidence/upload.html",
        {
            **admin.site.each_context(request),
            "entity": entity,
            "form": form,
            "title": "Upload private evidence",
        },
    )


@never_cache
@require_GET
def evidence_download(request, document_id):
    try:
        filename, content = verified_download(document_id, request.user)
    except EvidenceNotFound:
        return _missing()
    except PermissionDenied:
        return _denied()
    except EvidenceUnavailable:
        return _unavailable()
    # Never render private documents inline or delegate authorisation to the
    # storage provider. MIME is intentionally octet-stream.
    response = FileResponse(
        BytesIO(content),
        as_attachment=True,
        filename=filename,
        content_type="application/octet-stream",
    )
    return private_headers(response)
