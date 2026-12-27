from django.conf import settings


class StagingNoIndexMiddleware:
    """Do not let a synthetic staging deployment become a search listing."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if settings.ATLAS_STAGING:
            response["X-Robots-Tag"] = "noindex, nofollow"
            response["Cache-Control"] = "no-store"
        return response
