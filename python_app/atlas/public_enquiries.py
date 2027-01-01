"""Bounded, credential-free public enquiry API; no public read endpoints."""

import json
from datetime import datetime, time

from django import forms
from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import PublicEnquiry, PublicEnquiryRateBucket


class EnquiryForm(forms.Form):
    request_id = forms.UUIDField()
    purpose = forms.ChoiceField(choices=PublicEnquiry.Purpose.choices)
    name = forms.CharField(max_length=100)
    email = forms.EmailField(max_length=254)
    message = forms.CharField(max_length=2000)
    craft_region = forms.CharField(max_length=180, required=False)
    preferred_date = forms.CharField(max_length=100, required=False)
    party_size = forms.IntegerField(min_value=1, max_value=200, required=False)
    acknowledged_privacy = forms.BooleanField()
    website = forms.CharField(max_length=100, required=False)


def answer(status, payload):
    response = JsonResponse(payload, status=status)
    response["Cache-Control"] = "no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@csrf_exempt
@require_POST
def public_enquiry(request):
    # This endpoint never uses session authentication or browser credentials.
    # The edge validates the public-form Origin and forwards only bounded JSON.
    # Direct browser cross-origin requests, cookies and credential-bearing
    # requests fail closed; non-browser spam remains bounded by durable DB caps.
    if not settings.ATLAS_PUBLIC_ENQUIRIES_ENABLED:
        return answer(503, {"ok": False, "error": "not_available"})
    if (
        request.headers.get("Origin") != "https://artisanatlas.in"
        or request.headers.get("Cookie")
        or request.headers.get("Authorization")
        or request.content_type != "application/json"
    ):
        return answer(403, {"ok": False, "error": "invalid_request"})
    try:
        length = int(request.META.get("CONTENT_LENGTH", "-1"))
        if not 1 <= length <= 16384:
            return answer(413, {"ok": False, "error": "size"})
        body = request.body
        if len(body) != length or len(body) > 16384:
            return answer(413, {"ok": False, "error": "size"})
        data = json.loads(body)
    except (ValueError, UnicodeError, RequestDataTooBig):
        return answer(400, {"ok": False, "error": "invalid_request"})
    if not isinstance(data, dict):
        return answer(400, {"ok": False, "error": "invalid_request"})
    form = EnquiryForm(data)
    if not form.is_valid() or form.cleaned_data.get("website"):
        return answer(400, {"ok": False, "error": "invalid_fields"})
    values = dict(form.cleaned_data)
    values.pop("website", None)
    request_id = values.pop("request_id")
    values["email"] = values["email"].lower()
    today = timezone.localdate()
    start = timezone.make_aware(datetime.combine(today, time.min))
    with transaction.atomic():
        bucket, _ = PublicEnquiryRateBucket.objects.get_or_create(day=today)
        bucket = PublicEnquiryRateBucket.objects.select_for_update().get(pk=bucket.pk)
        existing = PublicEnquiry.objects.filter(pk=request_id).first()
        if existing:
            if any(getattr(existing, field) != value for field, value in values.items()):
                return answer(409, {"ok": False, "error": "request_conflict"})
            return answer(200, {"ok": True, "receipt": str(existing.pk)})
        if bucket.count >= 100:
            return answer(429, {"ok": False, "error": "rate_limit"})
        if PublicEnquiry.objects.filter(
            email=values["email"], created_at__gte=start
        ).count() >= 5:
            return answer(429, {"ok": False, "error": "rate_limit"})
        enquiry = PublicEnquiry.objects.create(id=request_id, **values)
        bucket.count += 1
        bucket.save(update_fields=["count"])
    return answer(201, {"ok": True, "receipt": str(enquiry.pk)})
