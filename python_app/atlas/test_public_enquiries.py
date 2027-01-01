import json
import uuid

from django.test import TestCase, override_settings

from .models import PublicEnquiry, PublicEnquiryRateBucket


@override_settings(ATLAS_PUBLIC_ENQUIRIES_ENABLED=True)
class PublicEnquiryTests(TestCase):
    path = "/public-enquiries/v1/"

    def post(self, **overrides):
        data = {
            "request_id": str(uuid.uuid4()), "purpose": "experience-visitor", "name": "Test Visitor",
            "email": "visitor@example.invalid", "message": "Test request",
            "acknowledged_privacy": True, "website": "",
        }
        data.update(overrides)
        return self.client.post(
            self.path, json.dumps(data), content_type="application/json",
            HTTP_ORIGIN="https://artisanatlas.in",
        )

    def test_receipt_after_durable_save(self):
        response = self.post()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(PublicEnquiry.objects.count(), 1)
        self.assertEqual(str(PublicEnquiry.objects.get().pk), response.json()["receipt"])
        self.assertEqual(PublicEnquiryRateBucket.objects.get().count, 1)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_invalid_honeypot_and_missing_privacy(self):
        self.assertEqual(self.post(website="spam").status_code, 400)
        self.assertEqual(self.post(acknowledged_privacy=False).status_code, 400)
        self.assertEqual(self.post(email="invalid").status_code, 400)
        self.assertEqual(PublicEnquiry.objects.count(), 0)

    def test_duplicate_request_is_idempotent(self):
        key = str(uuid.uuid4())
        self.assertEqual(self.post(request_id=key).status_code, 201)
        self.assertEqual(self.post(request_id=key).status_code, 200)
        self.assertEqual(self.post(request_id=key, message="changed").status_code, 409)
        self.assertEqual(PublicEnquiry.objects.count(), 1)

    def test_rate_limit(self):
        for _ in range(5):
            self.assertEqual(self.post().status_code, 201)
        self.assertEqual(self.post().status_code, 429)
        self.assertEqual(PublicEnquiry.objects.count(), 5)

    def test_cross_origin_and_read_rejected(self):
        response = self.client.post(
            self.path, "{}", content_type="application/json",
            HTTP_ORIGIN="https://other.invalid",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get(self.path).status_code, 405)

    @override_settings(ATLAS_PUBLIC_ENQUIRIES_ENABLED=False)
    def test_disabled_is_not_success(self):
        self.assertEqual(self.post().status_code, 503)
        self.assertEqual(PublicEnquiry.objects.count(), 0)
