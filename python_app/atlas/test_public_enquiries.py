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


class EnquiryWorkflowTests(TestCase):
    def setUp(self):
        from datetime import timedelta

        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Permission
        from django.utils import timezone

        self.today = timezone.localdate()
        self.yesterday = self.today - timedelta(days=1)
        self.tomorrow = self.today + timedelta(days=1)
        users = get_user_model()
        self.reader = users.objects.create_user("enquiry-reader", is_staff=True)
        self.editor = users.objects.create_user("enquiry-editor", is_staff=True)
        self.other = users.objects.create_user("unrelated-staff", is_staff=True)
        for user in (self.reader, self.editor):
            user.user_permissions.add(Permission.objects.get(codename="view_publicenquiry"))
        self.editor.user_permissions.add(Permission.objects.get(codename="change_publicenquiry"))
        self.new = self.record()
        self.urgent = self.record(purpose=PublicEnquiry.Purpose.CONSENT)
        self.due = self.record(status=PublicEnquiry.Status.WAITING, follow_up_on=self.yesterday)
        self.future = self.record(status=PublicEnquiry.Status.IN_PROGRESS, follow_up_on=self.tomorrow)
        self.closed = self.record(status=PublicEnquiry.Status.CLOSED, follow_up_on=self.yesterday)

    def record(self, **kwargs):
        values = {
            "purpose": PublicEnquiry.Purpose.GENERAL, "name": "Test person",
            "email": "private@example.invalid", "message": "Private original message",
            "acknowledged_privacy": True,
        }
        values.update(kwargs)
        return PublicEnquiry.objects.create(**values)

    def verified_client(self, user):
        from django.test import Client
        from django_otp import DEVICE_ID_SESSION_KEY
        from django_otp.plugins.otp_totp.models import TOTPDevice

        device = TOTPDevice.objects.create(user=user, name="test", confirmed=True)
        client = Client()
        client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
        session = client.session
        session[DEVICE_ID_SESSION_KEY] = device.persistent_id
        session.save()
        return client

    def test_dashboard_links_and_open_queue(self):
        from django.urls import reverse

        client = self.verified_client(self.reader)
        dashboard = client.get(reverse("admin:index"))
        self.assertContains(dashboard, "Enquiry follow-up")
        self.assertContains(dashboard, "?queue=urgent")
        self.assertContains(dashboard, "?queue=due")
        self.assertNotContains(dashboard, self.new.email)
        queue = dict((label, count) for label, count, _ in dashboard.context_data["enquiry_queue"])
        self.assertEqual(queue, {
            "Consent or correction requests": 1, "New enquiries": 2,
            "Follow-ups due": 1, "All open enquiries": 4,
        })
        url = reverse("admin:atlas_publicenquiry_changelist")
        for filter_name, expected in [
            ("active", {self.new.pk, self.urgent.pk, self.due.pk, self.future.pk}),
            ("new", {self.new.pk, self.urgent.pk}),
            ("urgent", {self.urgent.pk}),
            ("due", {self.due.pk}),
            ("closed", {self.closed.pk}),
        ]:
            response = client.get(url, {"queue": filter_name})
            self.assertEqual(response.status_code, 200)
            self.assertEqual({r.pk for r in response.context_data["cl"].result_list}, expected)
            self.assertNotContains(response, self.new.email)
        response = client.get(url)
        self.assertEqual(response.context_data["cl"].result_list[0].pk, self.urgent.pk)
        self.assertEqual(list(response.context_data["cl"].result_list)[-1].pk, self.closed.pk)

    def test_editor_can_change_workflow_but_not_original_request(self):
        from django.urls import reverse

        from .models import AuditLog

        client = self.verified_client(self.editor)
        url = reverse("admin:atlas_publicenquiry_change", args=[self.new.pk])
        response = client.get(url)
        self.assertContains(response, "Follow-up")
        self.assertContains(response, self.new.message)
        original = {k: getattr(self.new, k) for k in ("name", "email", "message", "purpose")}
        response = client.post(url, {
            "status": PublicEnquiry.Status.WAITING, "follow_up_on": self.tomorrow.isoformat(),
            "internal_note": "Contacted; awaiting reply", "message": "tampered",
            "email": "changed@example.invalid", "purpose": PublicEnquiry.Purpose.SALES,
            "_save": "Save",
        })
        self.assertEqual(response.status_code, 302)
        self.new.refresh_from_db()
        self.assertEqual(self.new.status, PublicEnquiry.Status.WAITING)
        self.assertEqual(self.new.follow_up_on, self.tomorrow)
        self.assertEqual(self.new.internal_note, "Contacted; awaiting reply")
        self.assertEqual({k: getattr(self.new, k) for k in original}, original)
        log = AuditLog.objects.get(action="enquiry_workflow_changed")
        self.assertEqual(log.actor, self.editor)
        self.assertEqual(log.details["to_status"], PublicEnquiry.Status.WAITING)
        self.assertNotIn("Contacted", str(log.details))
        self.assertNotIn(self.new.email, str(log.details))

    def test_permissions_and_mfa(self):
        from django.urls import reverse

        from .models import AuditLog

        index = reverse("admin:index")
        change = reverse("admin:atlas_publicenquiry_change", args=[self.new.pk])
        list_url = reverse("admin:atlas_publicenquiry_changelist")
        reader = self.verified_client(self.reader)
        unrelated = self.verified_client(self.other)
        self.assertEqual(reader.get(change).status_code, 200)
        self.assertEqual(reader.post(change, {"status": "closed"}).status_code, 403)
        self.assertEqual(unrelated.get(list_url).status_code, 403)
        self.assertNotContains(unrelated.get(index), "Enquiry follow-up")
        self.client.force_login(self.editor, backend="django.contrib.auth.backends.ModelBackend")
        self.assertEqual(self.client.get(list_url).status_code, 302)
        self.new.refresh_from_db()
        self.assertEqual(self.new.status, PublicEnquiry.Status.NEW)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_public_post_cannot_close_or_modify_followup(self):
        with self.settings(ATLAS_PUBLIC_ENQUIRIES_ENABLED=True):
            response = self.client.post("/public-enquiries/v1/", json.dumps({
                "request_id": str(uuid.uuid4()), "purpose": "experience-host",
                "name": "Test Host", "email": "host@example.invalid", "message": "Test",
                "acknowledged_privacy": True, "status": "closed",
                "follow_up_on": self.yesterday.isoformat(), "internal_note": "Injected",
            }), content_type="application/json", HTTP_ORIGIN="https://artisanatlas.in")
        self.assertEqual(response.status_code, 201)
        record = PublicEnquiry.objects.get(pk=response.json()["receipt"])
        self.assertEqual(record.status, PublicEnquiry.Status.NEW)
        self.assertIsNone(record.follow_up_on)
        self.assertEqual(record.internal_note, "")
