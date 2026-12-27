"""QR assets for already-authorized, issued passport IDs.

These rendering functions intentionally know no producer or product details.
Callers must check publication/consent and permissions before issuing exports.
"""
import re
import struct
import zlib
from dataclasses import dataclass
from io import BytesIO
from typing import Iterable
from urllib.parse import urlsplit
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import qrcode
from django.urls import reverse

PRODUCTION_ORIGIN = "https://artisanatlas.in"
MAX_BULK = 100
PUBLIC_ID_PATTERN = re.compile(r"AA-[A-Z0-9]+(?:-[A-Z0-9]+)*", re.ASCII)
GREEN = "#203E32"
GOLD = "#C69D60"
QUIET_ZONE = 4
MIN_MODULE_MM = 0.4


def validate_public_id(public_id: str) -> str:
    if (
        not isinstance(public_id, str)
        or len(public_id) > 45
        or not PUBLIC_ID_PATTERN.fullmatch(public_id)
    ):
        raise ValueError("Invalid public passport identifier.")
    return public_id


def production_url(public_id: str) -> str:
    """Encode only the canonical first-party route, never the request host."""
    public_id = validate_public_id(public_id)
    route = reverse("passport", args=[public_id])
    expected = f"/p/{public_id}/"
    if route != expected:
        raise ValueError("Canonical passport route changed; QR URL is not valid.")
    url = PRODUCTION_ORIGIN + route
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "artisanatlas.in"
        or parsed.path != expected
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("QR must use the permanent first-party passport URL.")
    return url


def _matrix(public_id: str) -> list[list[bool]]:
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, border=QUIET_ZONE)
    code.add_data(production_url(public_id))
    code.make(fit=True)
    return code.get_matrix()


def _path(matrix: list[list[bool]]) -> str:
    """One path with connected horizontal runs, avoiding raster dependencies."""
    commands = []
    for y, row in enumerate(matrix):
        x = 0
        while x < len(row):
            if not row[x]:
                x += 1
                continue
            start = x
            while x < len(row) and row[x]:
                x += 1
            width = x - start
            commands.append(f"M{start} {y}h{width}v1h-{width}Z")
    return "".join(commands)


def qr_svg(public_id: str) -> bytes:
    matrix = _matrix(public_id)
    side = len(matrix)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {side} {side}" width="{side * 8}" height="{side * 8}" '
        'role="img" shape-rendering="crispEdges">'
        f'<title>QR code for {escape(public_id)}</title>'
        f'<rect width="{side}" height="{side}" fill="#fff"/>'
        f'<path d="{_path(matrix)}" fill="#000"/></svg>'
    ).encode("utf-8")


def _png_chunk(kind: bytes, contents: bytes) -> bytes:
    crc = zlib.crc32(kind + contents) & 0xFFFFFFFF
    return struct.pack(">I", len(contents)) + kind + contents + struct.pack(">I", crc)


def qr_png(public_id: str, *, pixels_per_module: int = 12) -> bytes:
    """Encode a bounded, 8-bit grayscale PNG with no image processing dependency."""
    if type(pixels_per_module) is not int or not 4 <= pixels_per_module <= 48:
        raise ValueError("Choose 4–48 pixels per QR module.")
    matrix = _matrix(public_id)
    side = len(matrix) * pixels_per_module
    scale = pixels_per_module
    # PNG filter zero with grayscale 0=black, 255=white. Each module is an
    # integral pixel square, preserving the quiet zone. No input image parsing.
    raw = b"".join(
        (b"\x00" + b"".join((b"\x00" if filled else b"\xff") * scale for filled in row))
        * scale
        for row in matrix
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 0, 0, 0, 0))
        + _png_chunk(b"pHYs", struct.pack(">IIB", 11811, 11811, 1))
        + _png_chunk(b"IDAT", zlib.compress(raw, level=6))
        + _png_chunk(b"IEND", b"")
    )


@dataclass(frozen=True)
class LabelSpec:
    """Physical label dimensions in millimetres, without bleed."""

    width_mm: int = 60
    height_mm: int = 60

    def __post_init__(self):
        for dimension in (self.width_mm, self.height_mm):
            if type(dimension) is not int or not 42 <= dimension <= 150:
                raise ValueError("Label dimensions must be whole millimetres, 42–150.")

    def qr_side_mm(self, modules: int) -> float:
        side = min(self.width_mm - 8, self.height_mm - 20)
        if side / modules < MIN_MODULE_MM:
            raise ValueError("Label too small to print this QR reliably.")
        return side


def _id_lines(public_id: str, spec: LabelSpec) -> list[str]:
    # Courier/monospace ID: 6.5 pt, 0.6 em per character.
    per_line = int((spec.width_mm - 7) * 72 / 25.4 / (6.5 * 0.6))
    return [public_id[i : i + per_line] for i in range(0, len(public_id), per_line)]


def label_svg(public_id: str, spec: LabelSpec = LabelSpec()) -> bytes:
    matrix = _matrix(public_id)
    size = len(matrix)
    side = spec.qr_side_mm(size)
    x = (spec.width_mm - side) / 2
    center = spec.width_mm / 2
    identifiers = "".join(
        f'<text x="{center}" y="{spec.height_mm - 8 + i * 3}" '
        'font-family="monospace" font-size="2.293" text-anchor="middle">'
        f'{escape(line)}</text>' for i, line in enumerate(_id_lines(public_id, spec))
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {spec.width_mm} {spec.height_mm}" '
        f'width="{spec.width_mm}mm" height="{spec.height_mm}mm">'
        f'<title>Artisan Atlas label {escape(public_id)}</title>'
        f'<rect width="{spec.width_mm}" height="{spec.height_mm}" fill="#fff"/>'
        f'<rect x="1" y="1" width="{spec.width_mm - 2}" height="{spec.height_mm - 2}" '
        f'fill="none" stroke="{GOLD}" stroke-width=".3"/>'
        f'<text fill="{GREEN}" x="{center}" y="6" font-family="serif" font-size="3.6" '
        'font-weight="bold" text-anchor="middle">ARTISAN ATLAS</text>'
        f'<g transform="translate({x} 8) scale({side / size})" shape-rendering="crispEdges">'
        f'<rect width="{size}" height="{size}" fill="#fff"/>'
        f'<path d="{_path(matrix)}" fill="#000"/></g>'
        f'<g fill="{GREEN}">{identifiers}'
        f'<text x="{center}" y="{spec.height_mm - 2.7}" font-size="2.3" '
        'font-family="sans-serif" text-anchor="middle">Trace. Discover. Preserve.</text></g>'
        '</svg>'
    ).encode("utf-8")


def _checked_ids(public_ids: Iterable[str]) -> list[str]:
    checked = []
    seen = set()
    for public_id in public_ids:
        if len(checked) == MAX_BULK:
            raise ValueError(f"Export at most {MAX_BULK} passports at once.")
        public_id = validate_public_id(public_id)
        if public_id in seen:
            raise ValueError("Duplicate passport identifiers are not permitted.")
        checked.append(public_id)
        seen.add(public_id)
    if not checked:
        raise ValueError("Select at least one passport.")
    return checked


# PDF uses only vector paint commands and standard built-in Courier fonts.
# This deliberately limited writer emits documents from validated IDs and
# numeric dimensions; it accepts no PDF input, fonts, scripts, or attachments.
MM = 72 / 25.4


def _pdf_label(public_id: str, spec: LabelSpec, left: float, bottom: float) -> bytes:
    matrix = _matrix(public_id)
    modules = len(matrix)
    side = spec.qr_side_mm(modules) * MM
    width, height = spec.width_mm * MM, spec.height_mm * MM
    center = left + width / 2
    commands = ["q"]

    def rect(x, y, w, h, operation="f"):
        commands.append(f"{x:.5f} {y:.5f} {w:.5f} {h:.5f} re {operation}")

    def text(value, y, size, font="F1"):
        # Only fixed literals and strict ASCII public IDs reach this sink;
        # escape PDF string delimiters as an additional precaution.
        value = value.replace(chr(92), chr(92) * 2).replace("(", chr(92) + "(").replace(")", chr(92) + ")")
        x = center - len(value) * size * 0.6 / 2
        commands.append(f"BT /{font} {size:.2f} Tf {x:.3f} {y:.3f} Td ({value}) Tj ET")

    commands.append("1 1 1 rg")
    rect(left, bottom, width, height)
    commands.append("0.77647 0.61569 0.37647 RG")
    commands.append(f"{0.3 * MM:.5f} w")
    rect(left + MM, bottom + MM, width - 2 * MM, height - 2 * MM, "S")
    commands.append("0.12549 0.24314 0.19608 rg")
    text("ARTISAN ATLAS", bottom + height - 6 * MM, 10.2, "F2")
    qr_left = center - side / 2
    qr_top = bottom + height - 8 * MM
    module = side / modules
    commands.append("0 0 0 rg")
    for y, row in enumerate(matrix):
        for x, filled in enumerate(row):
            if filled:
                rect(qr_left + x * module, qr_top - (y + 1) * module, module, module)
    commands.append("0.12549 0.24314 0.19608 rg")
    for i, line in enumerate(_id_lines(public_id, spec)):
        text(line, bottom + (8 - 3 * i) * MM, 6.5)
    text("Trace. Discover. Preserve.", bottom + 2.7 * MM, 6.0)
    commands.append("Q")
    return ("\n".join(commands) + "\n").encode("ascii")


def _pdf_document(page_width: float, page_height: float, pages: list[bytes]) -> bytes:
    """Serialize a minimal static PDF 1.4 with exact cross-reference offsets."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # page tree, completed below
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold >>",
    ]
    page_refs = []
    for page in pages:
        page_id = len(objects) + 1
        stream_id = page_id + 1
        page_refs.append(f"{page_id} 0 R")
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_width:.5f} {page_height:.5f}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {stream_id} 0 R >>"
            ).encode("ascii")
        )
        stream = zlib.compress(page)
        objects.append(
            f"<< /Length {len(stream)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
            + stream + b"\nendstream"
        )
    objects[1] = (
        f"<< /Type /Pages /Count {len(page_refs)} /Kids [{' '.join(page_refs)}] >>"
    ).encode("ascii")
    result = BytesIO()
    result.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(result.tell())
        result.write(f"{index} 0 obj\n".encode("ascii"))
        result.write(obj)
        result.write(b"\nendobj\n")
    xref = result.tell()
    result.write(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        result.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    result.write(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return result.getvalue()


def label_sheet_pdf(
    public_ids: Iterable[str],
    spec: LabelSpec = LabelSpec(),
    *,
    page_size: str = "A4",
) -> bytes:
    """Vector print sheet(s), configurable label size; actual-size printing."""
    checked = _checked_ids(public_ids)
    if page_size not in {"A4", "LETTER"}:
        raise ValueError("Page size must be A4 or LETTER.")
    page_width, page_height = (210 * MM, 297 * MM) if page_size == "A4" else (612, 792)
    width, height = spec.width_mm * MM, spec.height_mm * MM
    margin, gap = 8 * MM, 3 * MM
    cols = int((page_width - 2 * margin + gap) // (width + gap))
    rows = int((page_height - 2 * margin + gap) // (height + gap))
    if cols < 1 or rows < 1:
        raise ValueError("Labels do not fit the requested page.")
    pages = []
    page = []
    for index, public_id in enumerate(checked):
        slot = index % (cols * rows)
        if index and slot == 0:
            pages.append(b"".join(page))
            page = []
        column, row = slot % cols, slot // cols
        left = margin + column * (width + gap)
        bottom = page_height - margin - height - row * (height + gap)
        page.append(_pdf_label(public_id, spec, left, bottom))
    pages.append(b"".join(page))
    return _pdf_document(page_width, page_height, pages)


def label_pdf(public_id: str, spec: LabelSpec = LabelSpec()) -> bytes:
    """One print-ready PDF with page exactly equal to physical label size."""
    validate_public_id(public_id)
    return _pdf_document(
        spec.width_mm * MM, spec.height_mm * MM, [_pdf_label(public_id, spec, 0, 0)]
    )


def bulk_zip(
    public_ids: Iterable[str],
    *,
    asset_format: str = "svg",
    spec: LabelSpec = LabelSpec(),
) -> bytes:
    """Bounded, in-memory export; filenames consist of validated public IDs."""
    checked = _checked_ids(public_ids)
    if asset_format not in {"svg", "png", "label-svg", "label-pdf"}:
        raise ValueError("Unsupported QR export format.")
    extension = asset_format.rsplit("-", 1)[-1]
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for public_id in checked:
            if asset_format == "svg":
                contents = qr_svg(public_id)
            elif asset_format == "png":
                contents = qr_png(public_id)
            elif asset_format == "label-svg":
                contents = label_svg(public_id, spec)
            else:
                contents = label_pdf(public_id, spec)
            archive.writestr(f"{public_id}.{extension}", contents)
    return output.getvalue()
