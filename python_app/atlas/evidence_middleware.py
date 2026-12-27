"""Early size bound before CSRF/multipart parsing and private response headers."""

from django.http import HttpResponse
from django.utils.cache import patch_vary_headers

from .evidence_storage import MAX_REQUEST_BYTES


def private_headers(response):
    response["Cache-Control"] = "private, no-store, no-cache, max-age=0, must-revalidate"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Frame-Options"] = "DENY"
    response["X-Robots-Tag"] = "noindex, noarchive, nosnippet"
    response["Referrer-Policy"] = "no-referrer"
    response["Content-Security-Policy"] = (
        "sandbox; default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    )
    patch_vary_headers(response, ["Cookie"])
    return response


class EvidenceRequestMiddleware:
    """Install before CSRF and every middleware that accesses request.POST."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path_info.startswith("/staff/evidence/"):
            return self.get_response(request)
        if request.method == "POST":
            # The WSGI/reverse-proxy body boundary must independently enforce
            # the same maximum. Reject missing/ambiguous lengths, including
            # chunked bodies that have no known length.
            supplied_length = request.META.get("CONTENT_LENGTH", "")
            if (
                not supplied_length.isascii()
                or not supplied_length.isdecimal()
                or len(supplied_length) > 10
            ):
                return private_headers(
                    HttpResponse("A bounded request body is required.", status=411)
                )
            size = int(supplied_length)
            if not 0 < size <= MAX_REQUEST_BYTES:
                return private_headers(HttpResponse("Upload request is too large.", status=413))
        response = self.get_response(request)
        # Permit normal HTML form presentation only; all downloadable bytes
        # remain sandboxed and attachments. No inline scripts or external hosts.
        if response.get("Content-Type", "").startswith("text/html") and request.path_info.endswith(
            "/upload/"
        ):
            response = private_headers(response)
            response["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self'; "
                "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
            )
            return response
        return private_headers(response)
