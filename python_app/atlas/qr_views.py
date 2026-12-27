"""Authenticated QR asset endpoints; no private data is encoded in assets."""

from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe
from django.views.decorators.vary import vary_on_cookie

from . import qr_exports as exports
from .security_policy import staff_has_permission
from .views import visible


def _require_export_permission(request):
    if not all(
        staff_has_permission(request.user, permission)
        for permission in ("atlas.view_passport", "atlas.export_passport")
    ):
        raise PermissionDenied


def _label_spec(params):
    try:
        width = int(params.get("width_mm", "60"))
        height = int(params.get("height_mm", "60"))
    except (TypeError, ValueError):
        raise ValueError("Invalid label dimensions.") from None
    return exports.LabelSpec(width, height)


def _response(content, filename, content_type, *, preview=False):
    result = HttpResponse(content, content_type=content_type)
    disposition = "inline" if preview else "attachment"
    result["Content-Disposition"] = f'{disposition}; filename="{filename}"'
    result["Cache-Control"] = "private, no-store"
    result["X-Content-Type-Options"] = "nosniff"
    return result


@staff_member_required
@require_safe
@vary_on_cookie
def qr_asset(request, public_id):
    _require_export_permission(request)
    passport = get_object_or_404(visible(), public_id=public_id)
    asset_format = request.GET.get("format", "svg")
    try:
        if asset_format == "svg":
            content = exports.qr_svg(passport.public_id)
            extension, content_type = "svg", "image/svg+xml"
        elif asset_format == "png":
            content = exports.qr_png(passport.public_id)
            extension, content_type = "png", "image/png"
        elif asset_format == "label-svg":
            content = exports.label_svg(passport.public_id, _label_spec(request.GET))
            extension, content_type = "svg", "image/svg+xml"
        elif asset_format == "label-pdf":
            content = exports.label_pdf(passport.public_id, _label_spec(request.GET))
            extension, content_type = "pdf", "application/pdf"
        else:
            raise ValueError("Unsupported QR export format.")
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))
    stem = passport.public_id + ("-label" if asset_format.startswith("label-") else "")
    return _response(
        content,
        f"{stem}.{extension}",
        content_type,
        preview=request.GET.get("preview") == "1",
    )


@staff_member_required
@require_POST
@csrf_protect
@vary_on_cookie
def qr_bulk(request):
    _require_export_permission(request)
    # Bound requests before querying or rendering. Reject the whole collection
    # if any ID is missing, unpublished, suspended, withdrawn or restricted.
    ids = request.POST.getlist("public_id")
    if not 1 <= len(ids) <= exports.MAX_BULK or len(ids) != len(set(ids)):
        return HttpResponseBadRequest("Select 1–100 unique passports.")
    try:
        for public_id in ids:
            exports.validate_public_id(public_id)
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))
    eligible = set(visible().filter(public_id__in=ids).values_list("public_id", flat=True))
    if eligible != set(ids):
        raise Http404
    asset_format = request.POST.get("format", "svg")
    try:
        if asset_format == "sheet-pdf":
            content = exports.label_sheet_pdf(
                ids, _label_spec(request.POST), page_size=request.POST.get("page_size", "A4")
            )
            return _response(content, "artisan-atlas-labels.pdf", "application/pdf")
        content = exports.bulk_zip(ids, asset_format=asset_format, spec=_label_spec(request.POST))
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))
    return _response(content, "artisan-atlas-qr.zip", "application/zip")
