import re
import shutil
import struct
import subprocess
import zlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from xml.etree import ElementTree
from zipfile import ZipFile

import zxingcpp
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import include, path, reverse

from . import qr_exports as exports
from .models import Entity, Kind, Passport
from .services import change_status, transition
from .test_helpers import approved_publish, verified_session

# Exercise the new URL routes without modifying the existing project's
# URL configuration while parallel development tasks are in progress.
urlpatterns = [
    path("", include("atlas.qr_urls")),
    path("", include("config.urls")),
]

ID = "AA-PRD-1234567890ABCDEF1234567890ABCDEF"
URL = f"https://artisanatlas.in/p/{ID}/"


def decode(image):
    result = zxingcpp.read_barcode(image)
    if result is None:
        return None
    return result.text


def rasterize_svg(svg):
    """Render exactly the emitted SVG paths onto a test raster independently."""
    root = ElementTree.fromstring(svg)
    side = int(root.attrib["viewBox"].split()[-1])
    scale = 12
    pixels = bytearray(b"\xff" * (side * scale) ** 2)
    raster_width = side * scale
    data = root.find("{http://www.w3.org/2000/svg}path").attrib["d"]
    # This parses the actual serialized path geometry rather than calling
    # qrcode or the generator's private matrix methods.
    parts = re.findall(r"M(\d+) (\d+)h(\d+)v1h-(\d+)Z", data)
    assert "".join(f"M{x} {y}h{width}v1h-{back}Z" for x, y, width, back in parts) == data
    for x_str, y_str, width_str, back in parts:
        x, y, width = map(int, (x_str, y_str, width_str))
        assert width == int(back)
        assert x >= 4 and y >= 4
        assert x + width <= side - 4 and y < side - 4
        for row in range(y * scale, (y + 1) * scale):
            start = row * raster_width + x * scale
            pixels[start : start + width * scale] = b"\x00" * (width * scale)
    return memoryview(pixels).cast("B", shape=[raster_width, raster_width])


def png_image(data):
    """Decode this test-generated PNG's bytes independently of the writer."""
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    offset = 8
    parts = {}
    while offset < len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        kind = data[offset + 4 : offset + 8]
        payload = data[offset + 8 : offset + 8 + length]
        crc = struct.unpack_from(">I", data, offset + 8 + length)[0]
        assert crc == zlib.crc32(kind + payload) & 0xFFFFFFFF
        parts[kind] = parts.get(kind, b"") + payload
        offset += length + 12
    width, height, depth, colour, compression, filter_method, interlace = struct.unpack(
        ">IIBBBBB", parts[b"IHDR"]
    )
    assert depth == 8 and colour == compression == filter_method == interlace == 0
    px, py, unit = struct.unpack(">IIB", parts[b"pHYs"])
    assert px == py == 11811 and unit == 1
    raw = zlib.decompress(parts[b"IDAT"])
    assert len(raw) == (width + 1) * height
    assert all(raw[i * (width + 1)] == 0 for i in range(height))
    pixels = b"".join(raw[i * (width + 1) + 1 : (i + 1) * (width + 1)] for i in range(height))
    return memoryview(pixels).cast("B", shape=[height, width])


def pgm_image(data):
    """Load the independent Poppler grayscale raster; generated test file only."""
    header = re.match(rb"P5\s+(\d+)\s+(\d+)\s+255\s", data)
    assert header is not None
    width, height = map(int, header.groups())
    pixels = data[header.end() :]
    assert len(pixels) == width * height
    return memoryview(pixels).cast("B", shape=[height, width])


class QRExportTests(SimpleTestCase):
    @override_settings(PUBLIC_ORIGIN="http://localhost:8000")
    def test_first_party_url_ignores_dev_host(self):
        self.assertEqual(exports.production_url(ID), URL)
        self.assertEqual(reverse("passport", args=[ID]), f"/p/{ID}/")
        for bad in ("https://evil.invalid", "AA-PRD-../evil", "AA-PRD-\r\n", "AA-PRD-\\x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                exports.production_url(bad)

    def test_qr_svg_real_code_and_quiet_zone(self):
        svg = exports.qr_svg(ID)
        self.assertEqual(decode(rasterize_svg(svg)), URL)
        root = ElementTree.fromstring(svg)
        self.assertNotIn("image", [e.tag.rsplit("}", 1)[-1] for e in root.iter()])

    def test_qr_png_independent_decoder(self):
        image = png_image(exports.qr_png(ID))
        self.assertEqual(decode(image), URL)
        self.assertEqual(image[0, 0], 255)

    def test_label_svg_dimensions_and_identifier(self):
        spec = exports.LabelSpec(70, 65)
        svg = exports.label_svg(ID, spec)
        root = ElementTree.fromstring(svg)
        self.assertEqual(root.attrib["width"], "70mm")
        self.assertEqual(root.attrib["height"], "65mm")
        self.assertIn(ID, "".join(root.itertext()))
        self.assertIn("ARTISAN ATLAS", "".join(root.itertext()))
        self.assertNotIn("href=", svg.decode())

    def test_label_pdf_and_sheet(self):
        spec = exports.LabelSpec(60, 65)
        self.assertTrue(exports.label_pdf(ID, spec).startswith(b"%PDF-"))
        self.assertTrue(exports.label_sheet_pdf([ID, "AA-PRD-OTHER"], spec).startswith(b"%PDF-"))
        with self.assertRaises(ValueError):
            exports.label_sheet_pdf([ID], spec, page_size="unknown")

    @skipUnless(shutil.which("pdftoppm"), "Poppler not installed")
    def test_printed_label_pdf_decodes(self):
        # Poppler performs independent print rasterization at common 300 DPI;
        # ZXing decodes the actual printed label, including its brand elements.
        with TemporaryDirectory() as directory:
            path_pdf = Path(directory) / "label.pdf"
            prefix = Path(directory) / "label"
            path_pdf.write_bytes(exports.label_pdf(ID))
            subprocess.run(
                ["pdftoppm", "-r", "300", "-gray", "-singlefile", str(path_pdf), str(prefix)],
                check=True,
                capture_output=True,
                timeout=15,
            )
            self.assertEqual(decode(pgm_image(prefix.with_suffix(".pgm").read_bytes())), URL)

    def test_zip_duplicate_limit_and_safe_filenames(self):
        second = "AA-PRD-OTHER"
        with ZipFile(BytesIO(exports.bulk_zip([ID, second], asset_format="png"))) as archive:
            self.assertEqual(archive.namelist(), [f"{ID}.png", f"{second}.png"])
            self.assertEqual(decode(png_image(archive.read(f"{ID}.png"))), URL)
        for ids in ([ID, ID], [], [f"AA-{i}" for i in range(101)], ["AA-PRD-../../x"]):
            with self.subTest(ids=ids[:2]), self.assertRaises(ValueError):
                exports.bulk_zip(ids)
        with self.assertRaises(ValueError):
            exports.LabelSpec(20, 20)


@override_settings(ROOT_URLCONF=__name__, SECURE_SSL_REDIRECT=False)
class QRHTTPTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.admin = user_model.objects.create_superuser(
            "qr-test", "qr@example.invalid", "test-only"
        )
        self.staff = user_model.objects.create_user("qr-staff", password="test-only", is_staff=True)
        entity = Entity.objects.create(kind=Kind.PRODUCT, name="QR test", category="woodcraft")
        self.passport = Passport.objects.create(entity=entity)
        self.path = f"/admin-qr/{self.passport.public_id}/"

    def publish(self):
        approved_publish(self.passport, self.admin)

    def test_unauthorized_and_draft(self):
        self.assertEqual(self.client.get(self.path).status_code, 302)
        verified_session(self.client, self.staff)
        self.assertEqual(self.client.get(self.path).status_code, 403)
        verified_session(self.client, self.admin)
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.assertEqual(
            self.client.post("/admin-qr/bulk/", {"public_id": self.passport.public_id}).status_code,
            404,
        )

    def test_published_preview_download_and_decoded_route(self):
        self.publish()
        verified_session(self.client, self.admin)
        result = self.client.get(self.path, {"format": "png", "preview": "1"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result["Content-Type"], "image/png")
        self.assertTrue(result["Content-Disposition"].startswith("inline;"))
        self.assertIn("no-store", result["Cache-Control"])
        url = decode(png_image(result.content))
        self.assertEqual(url, exports.production_url(self.passport.public_id))
        # Same canonical route reached by the decoded production URL, in the
        # isolated Django test database. No staging/production network requests.
        self.assertEqual(
            self.client.get(url.removeprefix(exports.PRODUCTION_ORIGIN)).status_code, 200
        )
        self.assertEqual(
            self.client.get(self.path, {"format": "label-pdf"})["Content-Type"], "application/pdf"
        )
        response = self.client.post(
            "/admin-qr/bulk/", {"public_id": [self.passport.public_id], "format": "sheet-pdf"}
        )
        self.assertEqual(response["Content-Type"], "application/pdf")
        response = self.client.post(
            "/admin-qr/bulk/", {"public_id": [self.passport.public_id], "format": "svg"}
        )
        self.assertEqual(response["Content-Type"], "application/zip")
        with ZipFile(BytesIO(response.content)) as archive:
            self.assertEqual(archive.namelist(), [f"{self.passport.public_id}.svg"])
        transition(self.passport.pk, self.admin, False)
        self.assertEqual(self.client.get(self.path).status_code, 404)

    def test_specific_export_permission_required(self):
        self.publish()
        self.staff.user_permissions.add(
            Permission.objects.get(codename="view_passport", content_type__app_label="atlas")
        )
        verified_session(self.client, self.staff)
        self.assertEqual(self.client.get(self.path).status_code, 403)
        self.assertEqual(
            self.client.post(
                "/admin-qr/bulk/", {"public_id": [self.passport.public_id]}
            ).status_code,
            403,
        )
        # Baseline clone predates custom permission migration. On the final
        # branch the model migration supplies this permission automatically.
        export, _ = Permission.objects.get_or_create(
            codename="export_passport",
            content_type=ContentType.objects.get_for_model(Passport),
            defaults={"name": "Can export published passport QR assets"},
        )
        self.staff.user_permissions.add(export)
        verified_session(self.client, self.staff)
        self.assertEqual(self.client.get(self.path).status_code, 200)
        self.assertEqual(
            self.client.post(
                "/admin-qr/bulk/", {"public_id": [self.passport.public_id]}
            ).status_code,
            200,
        )

    def test_bulk_post_enforces_csrf_and_rejects_get(self):
        self.publish()
        csrf_client = Client(enforce_csrf_checks=True)
        verified_session(csrf_client, self.admin)
        self.assertEqual(csrf_client.get("/admin-qr/bulk/").status_code, 405)
        self.assertEqual(
            csrf_client.post(
                "/admin-qr/bulk/", {"public_id": [self.passport.public_id]}
            ).status_code,
            403,
        )

    def test_invalid_format_and_dimensions(self):
        self.publish()
        verified_session(self.client, self.admin)
        for params in ({"format": "private"}, {"format": "label-svg", "width_mm": "3"}):
            self.assertEqual(self.client.get(self.path, params).status_code, 400)

    def test_admin_bulk_export_preparation_and_download(self):
        self.publish()
        second = Passport.objects.create(
            entity=Entity.objects.create(
                kind=Kind.PRODUCT, name="Second QR test", category="woodcraft"
            ),
        )
        approved_publish(second, self.admin)
        verified_session(self.client, self.admin)
        changelist = reverse("admin:atlas_passport_changelist")
        result = self.client.post(
            changelist,
            {
                "action": "prepare_qr_export",
                "_selected_action": [self.passport.pk, second.pk],
                "index": "0",
            },
        )
        self.assertEqual(result.status_code, 200)
        self.assertTemplateUsed(result, "staff/qr_bulk_prepare.html")
        self.assertContains(result, self.passport.public_id)
        self.assertContains(result, second.public_id)
        self.assertContains(result, reverse("qr-bulk"))
        self.assertNotContains(result, "Second QR test")
        self.assertIn("no-store", result["Cache-Control"])
        self.assertEqual(result["X-Robots-Tag"], "noindex, nofollow")
        bulk = self.client.post(
            reverse("qr-bulk"),
            {
                "public_id": [self.passport.public_id, second.public_id],
                "format": "sheet-pdf",
                "width_mm": "60",
                "height_mm": "60",
                "page_size": "LETTER",
            },
        )
        self.assertEqual(bulk.status_code, 200)
        self.assertTrue(bulk.content.startswith(b"%PDF-"))
        change_status(second.pk, self.admin, Passport.Status.SUSPENDED)
        denied = self.client.post(
            reverse("qr-bulk"),
            {"public_id": [self.passport.public_id, second.public_id], "format": "svg"},
        )
        self.assertEqual(denied.status_code, 404)

    def test_admin_bulk_export_refuses_drafts_and_view_only_staff(self):
        verified_session(self.client, self.admin)
        changelist = reverse("admin:atlas_passport_changelist")
        payload = {
            "action": "prepare_qr_export",
            "_selected_action": [self.passport.pk],
            "index": "0",
        }
        result = self.client.post(changelist, payload, follow=True)
        self.assertNotContains(result, "Download QR assets")
        self.assertContains(result, "The full selection must be issued and currently visible")
        self.publish()
        self.staff.user_permissions.add(
            Permission.objects.get(
                codename="view_passport", content_type=ContentType.objects.get_for_model(Passport)
            )
        )
        verified_session(self.client, self.staff)
        listing = self.client.get(changelist)
        self.assertEqual(listing.status_code, 200)
        self.assertNotContains(listing, "Prepare QR / print label export")
        result = self.client.post(changelist, payload, follow=True)
        self.assertNotContains(result, "Download QR assets")
