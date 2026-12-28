import csv
import io

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from atlas.test_helpers import verified_session

from .csv_io import FIELDS, export_records, import_records, spreadsheet_safe
from .models import ContactHistory, CRMEvent, Prospect, Suppression


class InstitutionalCRMTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_user("synthetic-crm", is_staff=True)
        cls.staff.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="founding_network")
        )
        cls.other = get_user_model().objects.create_user("synthetic-other", is_staff=True)

    def row(self, **kwargs):
        return {
            "institution_name": "Synthetic institution",
            "institution_type": "Test association",
            "country": "India",
            "state": "Test state",
            "institution_source": "https://example.invalid/official",
            **kwargs,
        }

    def upload(self, rows):
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        return SimpleUploadedFile(
            "synthetic.csv", stream.getvalue().encode(), content_type="text/csv"
        )

    def actor(self):
        self.staff.is_verified = lambda: True
        return self.staff

    def test_validation_and_dedupe(self):
        Prospect.objects.create(**self.row())
        with self.assertRaises(ValidationError):
            Prospect.objects.create(**self.row(institution_name="  SYNTHETIC Institution "))
        with self.assertRaises(ValidationError):
            Prospect.objects.create(
                **self.row(institution_name="second", public_email="public@example.invalid")
            )
        with self.assertRaises(ValidationError):
            Prospect.objects.create(**self.row(institution_name="second", producer_estimate=10))
        with self.assertRaises(ValidationError):
            Prospect.objects.create(
                **self.row(institution_name="second", decision_maker_name="Synthetic officer")
            )
        with self.assertRaises(ValidationError):
            Prospect.objects.create(**self.row(institution_name="second", score=100))

    def test_import_export_and_dedupe(self):
        actor = self.actor()
        row = self.row(
            public_phone="+91 1111111111",
            contact_source="https://example.invalid/contact",
            verified_on=str(timezone.localdate()),
        )
        result = import_records(actor, self.upload([row, row]))
        self.assertEqual(result, (1, 1))
        prospect = Prospect.objects.get()
        self.assertEqual(prospect.owner, actor)
        self.assertEqual(prospect.status, Prospect.Status.RESEARCH)
        export = export_records(actor, Prospect.objects.all())
        self.assertIn("'+91", export)
        self.assertEqual(CRMEvent.objects.count(), 2)
        self.assertTrue(spreadsheet_safe(" \u200b=2+2").startswith("'"))
        self.assertTrue(spreadsheet_safe("@formula").startswith("'"))
        self.assertTrue(spreadsheet_safe("＝formula").startswith("'"))

    def test_atomic_import_invalid_row_and_permissions(self):
        with self.assertRaises(PermissionDenied):
            import_records(self.staff, self.upload([self.row()]))
        with self.assertRaises(ValidationError):
            import_records(
                self.actor(), self.upload([self.row(), self.row(institution_name="=formula")])
            )
        self.assertFalse(Prospect.objects.exists())

    def test_suppression_blocks_contact_and_reopening(self):
        p = Prospect.objects.create(**self.row())
        Suppression.objects.create(
            prospect=p, scope="institution", reason="Synthetic opt-out", recorded_by=self.staff
        )
        p.refresh_from_db()
        self.assertEqual(p.status, Prospect.Status.SUPPRESSED)
        p.status = Prospect.Status.RESEARCH
        with self.assertRaises(ValidationError):
            p.save()
        with self.assertRaises(ValidationError):
            ContactHistory.objects.create(
                prospect=p,
                direction="outbound",
                channel="email",
                occurred_at=timezone.now(),
                summary="Synthetic",
                recorded_by=self.staff,
            )
        ContactHistory.objects.create(
            prospect=p,
            direction="inbound",
            channel="email",
            occurred_at=timezone.now(),
            summary="Synthetic",
            recorded_by=self.staff,
        )

    def test_private_admin_permission_and_mfa(self):
        list_url = reverse("admin:founding_network_prospect_changelist")
        import_url = reverse("admin:founding_network_prospect_import")
        self.assertEqual(self.client.get(list_url).status_code, 302)
        self.client.force_login(self.staff, backend="django.contrib.auth.backends.ModelBackend")
        self.assertEqual(self.client.get(list_url).status_code, 302)
        self.client.logout()
        verified_session(self.client, self.other)
        self.assertEqual(self.client.get(list_url).status_code, 403)
        self.assertEqual(self.client.get(import_url).status_code, 403)
        self.client.logout()
        verified_session(self.client, self.staff)
        response = self.client.post(import_url, {"csv_file": self.upload([self.row()])})
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.get(list_url), "Synthetic institution")
        self.assertEqual(self.client.get("/founding-network/").status_code, 404)

    def test_registration_dedupe_and_unknown_source_date(self):
        actor = self.actor()
        record = self.row(
            registration_identifier="SYN-001 / A",
            registration_source="https://example.invalid/registration",
            cluster="Synthetic cluster",
            producer_estimate=20,
            estimate_basis="Synthetic historical source, publication date unknown; unverified estimate, not a current producer count",
            estimate_source="https://example.invalid/estimate",
            verified_on=str(timezone.localdate()),
            contact_qualification_notes="Synthetic association's official route for institutional enquiries",
        )
        alias = self.row(
            institution_name="Synthetic alternate institutional name",
            district="Another synthetic district",
            registration_identifier="syn001a",
            registration_source="https://example.invalid/registration",
        )
        self.assertEqual(import_records(actor, self.upload([record, alias])), (1, 1))
        p = Prospect.objects.get()
        self.assertEqual(p.registration_key, "syn001a")
        self.assertIsNone(p.data_as_of)
        self.assertEqual(p.producer_estimate, 20)
        self.assertIsNone(p.passport_estimate)
        fields = next(csv.DictReader(io.StringIO(export_records(actor, Prospect.objects.all()))))
        self.assertEqual(fields["data_as_of"], "")
        self.assertEqual(fields["passport_estimate"], "")
        self.assertEqual(fields["cluster"], "Synthetic cluster")
        with self.assertRaises(ValidationError):
            Prospect.objects.create(**alias)
        with self.assertRaises(ValidationError):
            Prospect.objects.create(
                **self.row(
                    institution_name="Synthetic second", registration_identifier="another-no-source"
                )
            )

    def test_csv_request_gate_before_csrf_or_body_parsing(self):
        from django.test import Client

        from .middleware import MAX_REQUEST_BYTES

        client = Client(enforce_csrf_checks=True)
        url = reverse("admin:founding_network_prospect_import")
        for length, content_type, expected in (
            ("", "multipart/form-data; boundary=x", 411),
            ("invalid", "multipart/form-data; boundary=x", 411),
            (str(MAX_REQUEST_BYTES + 1), "multipart/form-data; boundary=x", 413),
            ("0", "multipart/form-data; boundary=x", 413),
            ("10", "text/csv", 415),
            ("10", "multipart/form-data", 415),
        ):
            with self.subTest(length=length, content_type=content_type):
                response = client.generic(
                    "POST", url, b"", content_type=content_type, CONTENT_LENGTH=length
                )
                self.assertEqual(response.status_code, expected)
                self.assertIn("no-store", response["Cache-Control"])
        response = client.generic(
            "POST",
            url,
            b"",
            content_type="multipart/form-data; boundary=x",
            CONTENT_LENGTH="10",
            HTTP_TRANSFER_ENCODING="chunked",
        )
        self.assertEqual(response.status_code, 411)
        self.assertEqual(client.put(url, "x", content_type="text/plain").status_code, 405)
        verified_session(client, self.staff)
        self.assertEqual(client.post(url, {"csv_file": self.upload([self.row()])}).status_code, 403)
        self.assertEqual(client.get(url).status_code, 200)
        token = client.cookies["csrftoken"].value
        self.assertEqual(
            client.post(
                url, {"csv_file": self.upload([self.row()]), "csrfmiddlewaretoken": token}
            ).status_code,
            302,
        )

    def test_dashboard_verified_and_unrecorded_outreach(self):
        p = Prospect.objects.create(
            **self.row(verified_on=timezone.localdate(), status=Prospect.Status.READY)
        )
        verified_session(self.client, self.staff)
        url = reverse("admin:founding_network_prospect_changelist")
        response = self.client.get(url)
        stats = dict(response.context["crm_stats"])
        self.assertEqual(stats["Discovered institutions"], 1)
        self.assertEqual(stats["Qualified or later (current status)"], 1)
        self.assertEqual(stats["Outbound contacts recorded"], "Not recorded")
        ContactHistory.objects.create(
            prospect=p,
            direction="outbound",
            channel="form",
            occurred_at=timezone.now(),
            summary="Synthetic contact history",
            recorded_by=self.staff,
        )
        response = self.client.get(url)
        self.assertEqual(dict(response.context["crm_stats"])["Outbound contacts recorded"], 1)
        self.client.logout()
        self.other.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="founding_network", codename="view_prospect"
            )
        )
        verified_session(self.client, self.other)
        stats = dict(self.client.get(url).context["crm_stats"])
        self.assertNotIn("Outbound contacts recorded", stats)
        self.assertNotIn("Institutions with recorded suppression (any scope)", stats)
