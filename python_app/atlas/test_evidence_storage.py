"""Actual filesystem-backed private upload/download for the explicit development opt-in."""

import hashlib
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import include, path, reverse

from .evidence_storage import (
    KEY_PREFIX,
    MAX_EVIDENCE_BYTES,
    MAX_REQUEST_BYTES,
    EvidenceNotFound,
    EvidenceUnavailable,
    private_storage,
    upload_evidence,
    validate_upload,
    verified_download,
)
from .models import AuditLog, Entity, EvidenceDocument, Kind
from .qr_exports import _pdf_document
from .test_helpers import verified_session

urlpatterns = [
    path("", include("atlas.evidence_urls")),
    path("admin/", admin.site.urls),
    path("", include("atlas.urls")),
]

MIDDLEWARE = list(settings.MIDDLEWARE)
if "atlas.evidence_middleware.EvidenceRequestMiddleware" not in MIDDLEWARE:
    MIDDLEWARE.insert(
        MIDDLEWARE.index("django.middleware.csrf.CsrfViewMiddleware"),
        "atlas.evidence_middleware.EvidenceRequestMiddleware",
    )


@override_settings(
    ROOT_URLCONF=__name__,
    MIDDLEWARE=MIDDLEWARE,
    ATLAS_EVIDENCE_ENABLED=True,
    ATLAS_EVIDENCE_ALLOW_LOCAL=True,
    ATLAS_EVIDENCE_PDF_ENABLED=True,
    ATLAS_STAGING=False,
    DEBUG=True,
    SECURE_SSL_REDIRECT=False,
)
class EvidenceStorageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.entity = Entity.objects.create(
            kind=Kind.MATERIAL, name="Synthetic test evidence subject"
        )

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        root_config = override_settings(ATLAS_EVIDENCE_LOCAL_ROOT=str(self.root))
        root_config.enable()
        self.addCleanup(root_config.disable)
        self.uploader = self.staff("uploader", "add_evidencedocument", "view_entity")
        self.reviewer = self.staff(
            "reviewer", "view_private_evidence", "view_evidencedocument", "view_entity"
        )
        self.other = self.staff("other", "view_entity", "view_evidencedocument")

    @staticmethod
    def staff(name, *permissions):
        user = get_user_model().objects.create_user(name, is_staff=True)
        user.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="atlas", codename__in=permissions)
        )
        return user

    @staticmethod
    def text_file(name="evidence.txt", content=b"Private synthetic text evidence.\n"):
        return SimpleUploadedFile(name, content, content_type="text/plain")

    def upload(self, file=None, client=None):
        client = client or self.client
        return client.post(
            reverse("evidence_upload", args=[self.entity.pk]),
            {
                "document": file or self.text_file(),
                "approved_public": True,
                "storage_key": "attacker",
                "uploaded_by": self.reviewer.pk,
            },
        )

    def test_actual_upload_download_auth_hash_and_headers(self):
        verified_session(self.client, self.uploader)
        body = b"Private evidence, synthetic content.\n"
        response = self.upload(self.text_file("private evidence.txt", body))
        self.assertEqual(response.status_code, 302)
        document = EvidenceDocument.objects.get()
        self.assertEqual(document.entity, self.entity)
        self.assertEqual(document.uploaded_by, self.uploader)
        self.assertFalse(document.approved_public)
        self.assertEqual(document.display_name, "private-evidence.txt")
        self.assertTrue(document.storage_key.startswith(KEY_PREFIX))
        self.assertNotIn(document.display_name, document.storage_key)
        self.assertEqual(document.sha256, hashlib.sha256(body).hexdigest())
        object_path = self.root / document.storage_key
        self.assertEqual(object_path.read_bytes(), body)
        self.assertEqual(stat.S_IMODE(object_path.stat().st_mode), 0o600)
        self.assertEqual(AuditLog.objects.get(action="evidence_upload").actor, self.uploader)
        url = reverse("evidence_download", args=[document.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        verified_session(self.client, self.reviewer)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), body)
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertEqual(
            response["Content-Disposition"], 'attachment; filename="private-evidence.txt"'
        )
        self.assertIn("private", response["Cache-Control"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", response["Content-Security-Policy"])
        self.assertIn("Cookie", response["Vary"])
        self.assertEqual(AuditLog.objects.get(action="evidence_download").actor, self.reviewer)
        with self.assertRaises(NotImplementedError):
            private_storage().url(document.storage_key)

    def test_private_metadata_permissions_and_mfa(self):
        route = reverse("evidence_upload", args=[self.entity.pk])
        self.assertEqual(self.client.get(route).status_code, 403)
        self.client.force_login(self.uploader, backend="django.contrib.auth.backends.ModelBackend")
        self.assertEqual(self.upload().status_code, 403)
        self.client.logout()
        verified_session(self.client, self.other)
        self.assertEqual(self.upload().status_code, 403)
        self.assertEqual(self.client.get(reverse("evidence_download", args=[1])).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("evidence_download", args=[99999])).status_code, 403
        )
        self.assertFalse(EvidenceDocument.objects.exists())
        self.assertFalse(AuditLog.objects.exists())

    def test_csrf_and_body_bound(self):
        client = Client(enforce_csrf_checks=True)
        verified_session(client, self.uploader)
        url = reverse("evidence_upload", args=[self.entity.pk])
        self.assertEqual(client.post(url, {"document": self.text_file()}).status_code, 403)
        get = client.get(url)
        self.assertEqual(get.status_code, 200)
        self.assertContains(get, "Upload private evidence")
        self.assertIn("no-store", get["Cache-Control"])
        self.assertIn("form-action 'self'", get["Content-Security-Policy"])
        token = client.cookies["csrftoken"].value
        self.assertEqual(
            client.post(
                url,
                {"document": self.text_file(), "csrfmiddlewaretoken": token},
            ).status_code,
            302,
        )
        oversized = client.generic(
            "POST",
            url,
            b"",
            content_type="multipart/form-data; boundary=fake",
            CONTENT_LENGTH=str(MAX_REQUEST_BYTES + 1),
        )
        self.assertEqual(oversized.status_code, 413)
        missing = client.generic(
            "POST",
            url,
            b"",
            content_type="multipart/form-data; boundary=fake",
            CONTENT_LENGTH="",
        )
        self.assertEqual(missing.status_code, 411)
        self.assertEqual(EvidenceDocument.objects.count(), 1)

    def test_multiple_files_and_invalid_uploads(self):
        verified_session(self.client, self.uploader)
        response = self.client.post(
            reverse("evidence_upload", args=[self.entity.pk]),
            {"document": [self.text_file(), self.text_file("second.txt")]},
        )
        self.assertContains(response, "Select exactly one")
        for upload in (
            self.text_file("script.html", b"<script>alert(1)</script>"),
            self.text_file(content=b"\x00malicious binary"),
            self.text_file(content=b"<html>test</html>"),
            self.text_file(content=b"\xff invalid"),
            SimpleUploadedFile("image.png", b"\x89PNG\r\n", content_type="image/png"),
            SimpleUploadedFile("wrong.pdf", b"not a pdf", content_type="application/pdf"),
            SimpleUploadedFile("fake.txt", b"\x7fELF", content_type="text/plain"),
        ):
            with self.subTest(upload=upload.name):
                response = self.upload(upload)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(EvidenceDocument.objects.exists())
        with self.assertRaises(ValidationError):
            validate_upload(self.text_file(content=b"x" * (MAX_EVIDENCE_BYTES + 1)))
        self.assertFalse(AuditLog.objects.exists())

    def test_static_pdf_screening(self):
        pdf = _pdf_document(100, 100, [b"0 0 10 10 re S\n"])
        file = SimpleUploadedFile("support.pdf", pdf, content_type="application/pdf")
        filename, mime, body = validate_upload(file)
        self.assertEqual((filename, mime, body), ("support.pdf", "application/pdf", pdf))
        with override_settings(ATLAS_EVIDENCE_PDF_ENABLED=False):
            with self.assertRaises(ValidationError):
                validate_upload(
                    SimpleUploadedFile("support.pdf", pdf, content_type="application/pdf")
                )
        for malicious in (
            pdf.replace(b"/Type /Catalog", b"/Type /Catalog /J#61vaScript"),
            pdf.replace(b"/Type /Catalog", b"/Type /Catalog /ObjStm"),
            pdf.replace(b"xref\n", b"bad!\n", 1),
            pdf + b"garbage",
            b"%PDF-1.4\n<script>alert(1)</script>",
        ):
            with self.subTest(malicious=malicious[:50]):
                with self.assertRaises(ValidationError):
                    validate_upload(
                        SimpleUploadedFile("support.pdf", malicious, content_type="application/pdf")
                    )
        verified_session(self.client, self.uploader)
        self.assertEqual(
            self.upload(
                SimpleUploadedFile("support.pdf", pdf, content_type="application/pdf")
            ).status_code,
            302,
        )
        doc = EvidenceDocument.objects.get()
        self.assertEqual(doc.content_type, "application/pdf")
        self.assertEqual((self.root / doc.storage_key).read_bytes(), pdf)

    def test_missing_tampered_and_untrusted_objects(self):
        verified_session(self.client, self.uploader)
        self.assertEqual(self.upload().status_code, 302)
        document = EvidenceDocument.objects.get()
        object_path = self.root / document.storage_key
        stored = object_path.read_bytes()
        # Same length, changed hash: neither returned nor audited as download.
        object_path.write_bytes(b"x" * len(stored))
        self.client.logout()
        verified_session(self.client, self.reviewer)
        url = reverse("evidence_download", args=[document.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        object_path.unlink()
        self.assertEqual(self.client.get(url).status_code, 404)
        unknown = reverse("evidence_download", args=[999999])
        self.assertEqual(self.client.get(unknown).status_code, 404)
        legacy = EvidenceDocument.objects.create(
            entity=self.entity,
            storage_key="private/legacy.txt",
            display_name="legacy.txt",
            content_type="text/plain",
            size_bytes=20,
            uploaded_by=self.uploader,
        )
        self.assertEqual(
            self.client.get(reverse("evidence_download", args=[legacy.pk])).status_code, 404
        )
        self.assertFalse(AuditLog.objects.filter(action="evidence_download").exists())

    def test_pdf_or_text_never_public_even_with_legacy_approval(self):
        verified_session(self.client, self.uploader)
        self.assertEqual(self.upload().status_code, 302)
        doc = EvidenceDocument.objects.get()
        doc.approved_public = True
        doc.approved_by = self.reviewer
        from django.utils import timezone

        doc.approved_at = timezone.now()
        doc.save()
        self.client.logout()
        self.assertEqual(
            self.client.get(reverse("evidence_download", args=[doc.pk])).status_code, 403
        )
        self.assertEqual(self.client.get("/media/" + doc.storage_key).status_code, 404)
        self.assertEqual(self.client.get("/static/" + doc.storage_key).status_code, 404)

    def test_fail_closed_configuration(self):
        verified_session(self.client, self.uploader)
        with override_settings(ATLAS_EVIDENCE_ENABLED=False):
            self.assertEqual(self.upload().status_code, 503)
        with override_settings(DEBUG=False):
            self.assertEqual(self.upload().status_code, 503)
        with override_settings(ATLAS_STAGING=True):
            self.assertEqual(self.upload().status_code, 503)
        with override_settings(ATLAS_EVIDENCE_LOCAL_ROOT=str(settings.BASE_DIR / "evidence")):
            self.assertEqual(self.upload().status_code, 503)
        with override_settings(
            ATLAS_EVIDENCE_ALLOW_LOCAL=False,
            ATLAS_EVIDENCE_PRIVATE_BACKEND_VERIFIED=True,
        ):
            self.assertEqual(self.upload().status_code, 503)
        self.assertFalse(EvidenceDocument.objects.exists())
        self.assertFalse(AuditLog.objects.exists())

    def test_transaction_rollback_cleans_object_and_audit(self):
        from django_otp.plugins.otp_totp.models import TOTPDevice

        self.uploader.otp_device = TOTPDevice.objects.create(
            user=self.uploader, name="safe-test", confirmed=True
        )
        self.uploader.is_verified = lambda: True
        with patch(
            "atlas.evidence_storage.AuditLog.objects.create",
            side_effect=RuntimeError("synthetic failure"),
        ):
            with self.assertRaises(EvidenceUnavailable):
                upload_evidence(self.entity.pk, self.uploader, self.text_file())
        self.assertFalse(EvidenceDocument.objects.exists())
        self.assertFalse(AuditLog.objects.exists())
        self.assertFalse(any(item.is_file() for item in self.root.rglob("*")))

    def test_download_service_checks_permission_before_lookup(self):
        with self.assertRaises(PermissionDenied):
            verified_download(123, self.reviewer)  # no OTP on this non-request user
        self.reviewer.is_verified = lambda: True
        with self.assertRaises(EvidenceNotFound):
            verified_download(2**70, self.reviewer)

    def test_size_claim_mismatch(self):
        class DishonestUpload:
            name = "test.txt"
            content_type = "text/plain"
            size = 1

            def chunks(self, **kwargs):
                yield b"longer than claimed"

        with self.assertRaises(ValidationError):
            validate_upload(DishonestUpload())
