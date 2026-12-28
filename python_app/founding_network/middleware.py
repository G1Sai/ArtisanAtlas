"""Reject unbounded CSV transport before CSRF/multipart parsing."""

from django.http import HttpResponse, HttpResponseNotAllowed
from django.utils.cache import patch_vary_headers

from .csv_io import MAX_BYTES

IMPORT_PATH = "/admin/founding_network/prospect/import-csv"
MAX_REQUEST_BYTES = MAX_BYTES + 16 * 1024


def private_response(response):
    response["Cache-Control"] = "private, no-store, no-cache, max-age=0, must-revalidate"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Robots-Tag"] = "noindex, noarchive, nosnippet"
    patch_vary_headers(response, ["Cookie"])
    return response


class CRMImportMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info.rstrip("/") != IMPORT_PATH:
            return self.get_response(request)
        if request.method not in ("GET", "HEAD", "POST"):
            return private_response(HttpResponseNotAllowed(["GET", "HEAD", "POST"]))
        if request.method == "POST":
            # Content-Length comes from WSGI/ASGI. The reverse proxy must
            # independently enforce body boundaries and reject ambiguous framing.
            length = request.META.get("CONTENT_LENGTH", "")
            transfer = request.META.get("HTTP_TRANSFER_ENCODING", "")
            if (
                transfer
                or not isinstance(length, str)
                or not length.isascii()
                or not length.isdecimal()
                or len(length) > 10
            ):
                return private_response(
                    HttpResponse("A bounded request body is required.", status=411)
                )
            if not 0 < int(length) <= MAX_REQUEST_BYTES:
                return private_response(HttpResponse("CSV request is too large.", status=413))
            boundary = request.content_params.get("boundary", "")
            if (
                request.content_type != "multipart/form-data"
                or not boundary
                or len(boundary) > 70
                or not boundary.isascii()
            ):
                return private_response(HttpResponse("Use a multipart CSV upload.", status=415))
        return private_response(self.get_response(request))
