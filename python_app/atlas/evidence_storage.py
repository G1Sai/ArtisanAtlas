"""Private evidence storage; disabled unless an authorised backend is configured.

The storage alias is separate from every public/static/media backend. No public
or signed URLs are generated. Downloads are authenticated, integrity-checked
attachments; the object store is never a web delivery endpoint.

PDF validation accepts a deliberately small classic-xref, static PDF subset.
No uploaded file is parsed by a PDF/image renderer or unpacked/decompressed.
This is content screening, not malware detection or certification that a file
is safe to open. PDFs require separate explicit enablement; plain UTF-8 text is
available without additional parser dependencies.
"""

import hashlib
import hmac
import logging
import os
import re
import stat
import unicodedata
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, InMemoryStorage, Storage, storages
from django.db import transaction

from .models import AuditLog, Entity, EvidenceDocument
from .security_policy import require_staff_permission

logger = logging.getLogger(__name__)

MAX_EVIDENCE_BYTES = 5 * 1024 * 1024
MAX_REQUEST_BYTES = MAX_EVIDENCE_BYTES + 64 * 1024
KEY_PREFIX = "private/evidence/v1/"
KEY_PATTERN = re.compile(r"private/evidence/v1/[0-9a-f]{32}\Z")
# Non-active single-revision PDFs only, using an exact bounded xref table.
_PDF_HEADER = re.compile(rb"%PDF-1\.[0-7](?:\r\n|\n|\r)")
_PDF_TRAILER = re.compile(rb"startxref[\s]+([0-9]{1,10})[\s]+%%EOF[\t\r\n ]{0,16}\Z")
_PDF_NAME = re.compile(rb"/([^\x00\t\n\r\f ()<>\[\]{}/%]{1,300})(?=[\x00\t\n\r\f ()<>\[\]{}/%]|$)")
_PDF_NAME_ESCAPE = re.compile(rb"#([0-9A-Fa-f]{2})")
_BLOCKED_PDF_NAMES = {
    b"AA",
    b"Action",
    b"OpenAction",
    b"JS",
    b"JavaScript",
    b"Launch",
    b"SubmitForm",
    b"ImportData",
    b"GoToR",
    b"GoToE",
    b"URI",
    b"AcroForm",
    b"XFA",
    b"Annots",
    b"RichMedia",
    b"RichMediaContent",
    b"RichMediaSettings",
    b"Movie",
    b"Sound",
    b"FileAttachment",
    b"EmbeddedFile",
    b"EmbeddedFiles",
    b"Filespec",
    b"AF",
    b"F",
    b"UF",
    b"Names",
    b"3D",
    b"Collection",
    b"Rendition",
    b"Screen",
    b"Encrypt",
    b"Crypt",
    b"ObjStm",
    b"XRef",
    b"XRefStm",
    b"Prev",
    b"JBIG2Decode",
    b"PS",
    b"PostScript",
}


class EvidenceUnavailable(Exception):
    """Generic operational failure; do not expose backend details."""


class EvidenceNotFound(Exception):
    """Missing or untrusted evidence; identical outward response."""


class _DevelopmentOnlyStorage(FileSystemStorage):
    def url(self, name):
        raise NotImplementedError("Private evidence must never have a direct URL.")


def _private_local_storage():
    if not (
        settings.DEBUG
        and not getattr(settings, "ATLAS_STAGING", False)
        and getattr(settings, "ATLAS_EVIDENCE_ALLOW_LOCAL", False) is True
    ):
        raise EvidenceUnavailable("Private evidence storage is not configured.")
    try:
        configured_root = getattr(settings, "ATLAS_EVIDENCE_LOCAL_ROOT", None)
        if not configured_root:
            raise ValueError
        root = Path(configured_root)
        if not root.is_absolute() or root.resolve() != root:
            raise ValueError
        # Development evidence must never enter the source tree, static root,
        # media root, or an ancestor of any of those paths.
        for published in (
            settings.BASE_DIR,
            settings.STATIC_ROOT,
            getattr(settings, "MEDIA_ROOT", None),
        ):
            if published:
                candidate = Path(published).resolve()
                if root == candidate or root in candidate.parents or candidate in root.parents:
                    raise ValueError
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not root.is_dir() or stat.S_IMODE(root.stat().st_mode) & 0o077:
            raise ValueError
        if hasattr(os, "getuid") and root.stat().st_uid != os.getuid():
            raise ValueError
        return _DevelopmentOnlyStorage(
            location=root, file_permissions_mode=0o600, directory_permissions_mode=0o700
        )
    except (OSError, TypeError, ValueError):
        raise EvidenceUnavailable("Private evidence storage is not configured.") from None


def private_storage():
    """Resolve only a separately configured, explicitly verified private backend."""
    if getattr(settings, "ATLAS_EVIDENCE_ENABLED", False) is not True:
        raise EvidenceUnavailable("Private evidence storage is not enabled.")
    # Filesystem objects are allowed only with explicit development opt-in.
    if getattr(settings, "ATLAS_EVIDENCE_ALLOW_LOCAL", False) is True:
        return _private_local_storage()
    # This flag must only be set after verifying provider-level private bucket
    # settings and scoped credentials; it is not itself a bucket ACL control.
    if (
        getattr(settings, "ATLAS_EVIDENCE_PRIVATE_BACKEND_VERIFIED", False) is not True
        or "evidence" not in settings.STORAGES
    ):
        raise EvidenceUnavailable("Private evidence storage is not configured.")
    config = settings.STORAGES["evidence"]
    # Prevent aliasing default/static storage by accidentally copying settings.
    if any(config == settings.STORAGES.get(alias) for alias in ("default", "staticfiles")):
        raise EvidenceUnavailable("Private evidence storage is not configured.")
    try:
        storage = storages["evidence"]
        if not isinstance(storage, Storage) or isinstance(
            storage, (FileSystemStorage, InMemoryStorage)
        ):
            raise ValueError
        return storage
    except Exception:  # Do not return connection strings, secrets or provider exceptions.
        logger.error("Private evidence storage backend could not be initialised.")
        raise EvidenceUnavailable("Private evidence storage is not configured.") from None


def _safe_display_name(raw_name, extension):
    name = unicodedata.normalize("NFKC", str(raw_name or ""))
    leaf = name.replace("\\", "/").rsplit("/", 1)[-1]
    suffix = "." + extension
    if not leaf.lower().endswith(suffix):
        raise ValidationError(f"Use a .{extension} file.")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", leaf[: -len(suffix)]).strip("-_")
    return (stem[:100] or "evidence") + suffix


def _validate_plain_text(data):
    try:
        content = data.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        raise ValidationError("Text evidence must be UTF-8 encoded.") from None
    if not content.strip() or any(
        unicodedata.category(char).startswith("C") and char not in "\t\r\n" for char in content
    ):
        raise ValidationError("Text evidence contains unsupported control characters.")
    if re.match(r"\s*<(?:!doctype|html|script|svg|\?xml)", content, flags=re.IGNORECASE):
        raise ValidationError("HTML, XML, scripts and executable formats are not accepted.")


def _validate_pdf(data):
    # Check exact header and single EOF/startxref. Neither checking a MIME string
    # nor a magic prefix alone suffices for this intentionally restricted format.
    match = _PDF_TRAILER.search(data[-160:])
    if not _PDF_HEADER.match(data) or match is None or data.count(b"%%EOF") != 1:
        raise ValidationError("Provide a static, single-revision PDF with a valid trailer.")
    offset = int(match.group(1))
    end = len(data) - len(data[-160:]) + match.start()
    if not 0 < offset < end or data[offset : offset + 4] != b"xref":
        raise ValidationError("This PDF requires a classic cross-reference table.")
    # Decode escaped PDF names, including /J#61vaScript. No streams are
    # decompressed, and object streams and active features are rejected.
    for entry in _PDF_NAME.finditer(data):
        name = _PDF_NAME_ESCAPE.sub(lambda item: bytes([int(item.group(1), 16)]), entry.group(1))
        if name in _BLOCKED_PDF_NAMES:
            raise ValidationError(
                "PDF active content, forms, encryption and attachments are not accepted."
            )

    xref_data = data[offset:end]
    if len(xref_data) > 512 * 1024:
        raise ValidationError("The PDF cross-reference table is too large.")
    parts = xref_data.split(b"trailer")
    if len(parts) != 2:
        raise ValidationError("PDF cross-reference table is malformed.")
    xref, trailer = parts
    lines = [line.strip() for line in xref.splitlines() if line.strip()]
    if not lines or lines.pop(0) != b"xref":
        raise ValidationError("Invalid PDF cross-reference table.")
    records = {}
    i = 0
    entries = 0
    while i < len(lines):
        sub = re.fullmatch(rb"([0-9]{1,8})[\t ]+([0-9]{1,5})", lines[i])
        if not sub:
            raise ValidationError("Invalid PDF cross-reference subsection.")
        start, count = map(int, sub.groups())
        i += 1
        entries += count
        if count < 1 or entries > 10000 or i + count > len(lines):
            raise ValidationError("PDF cross-reference table exceeds limits or is incomplete.")
        for object_no, line in enumerate(lines[i : i + count], start):
            item = re.fullmatch(rb"([0-9]{10})[\t ]+([0-9]{5})[\t ]+([nf])", line)
            if not item:
                raise ValidationError("PDF cross-reference entry is invalid.")
            obj_offset = int(item.group(1))
            generation = int(item.group(2))
            if object_no in records:
                raise ValidationError("Duplicate PDF cross-reference object.")
            records[object_no] = (obj_offset, generation, item.group(3))
            if item.group(3) == b"n":
                if not 0 < obj_offset < offset:
                    raise ValidationError("PDF cross-reference offset is invalid.")
                header = rb"%d[\t\r\n ]+%d[\t\r\n ]+obj(?=[\t\r\n ])" % (object_no, generation)
                if not re.match(header, data[obj_offset : obj_offset + 64]):
                    raise ValidationError("PDF cross-reference does not point to an object.")
        i += count
    root = re.search(rb"/Root[\t\r\n ]+([0-9]{1,8})[\t\r\n ]+([0-9]{1,5})[\t\r\n ]+R\b", trailer)
    if not root:
        raise ValidationError("PDF catalog reference is missing.")
    root_no, root_gen = map(int, root.groups())
    item = records.get(root_no)
    if item is None or item[1:] != (root_gen, b"n"):
        raise ValidationError("PDF catalog is invalid.")
    root_object = data[item[0] : item[0] + 4096].split(b"endobj", 1)
    if len(root_object) != 2 or not re.search(rb"/Type[\t\r\n ]*/Catalog\b", root_object[0]):
        raise ValidationError("PDF catalog is invalid.")
    size = re.search(rb"/Size[\t\r\n ]+([0-9]{1,8})\b", trailer)
    if size is None or not records or max(records) + 1 > int(size.group(1)):
        raise ValidationError("PDF object count is invalid.")


def validate_upload(upload):
    """Bound the actual content read; do not trust the supplied MIME or size."""
    mime = (getattr(upload, "content_type", None) or "").lower()
    extension = {"text/plain": "txt", "application/pdf": "pdf"}.get(mime)
    if not extension:
        raise ValidationError(
            "Only UTF-8 text and explicitly enabled static PDF evidence are accepted."
        )
    if (
        mime == "application/pdf"
        and getattr(settings, "ATLAS_EVIDENCE_PDF_ENABLED", False) is not True
    ):
        raise ValidationError("PDF evidence is not enabled. Use UTF-8 plain text.")
    filename = _safe_display_name(getattr(upload, "name", None), extension)
    claimed = getattr(upload, "size", None)
    if not isinstance(claimed, int) or not 0 < claimed <= MAX_EVIDENCE_BYTES:
        raise ValidationError("Evidence must be non-empty and at most 5 MiB.")
    pieces = bytearray()
    for chunk in upload.chunks(chunk_size=64 * 1024):
        if not isinstance(chunk, bytes) or len(pieces) + len(chunk) > MAX_EVIDENCE_BYTES:
            raise ValidationError("Evidence exceeds the file size limit.")
        pieces.extend(chunk)
    data = bytes(pieces)
    if not data or len(data) != claimed:
        raise ValidationError("The uploaded file size did not match its content.")
    if extension == "txt":
        _validate_plain_text(data)
    else:
        _validate_pdf(data)
    return filename, mime, data


def require_upload(actor):
    for permission in ("atlas.add_evidencedocument", "atlas.view_entity"):
        require_staff_permission(actor, permission)


def require_private_download(actor):
    for permission in (
        "atlas.view_private_evidence",
        "atlas.view_evidencedocument",
        "atlas.view_entity",
    ):
        require_staff_permission(actor, permission)


def _remove_uncommitted_object(storage, key):
    # Object store + SQL cannot be one transaction. On known rollback remove the
    # object; if database outcome is unknown, keep it private for reconciliation
    # rather than deleting data that may be referenced by a committed record.
    try:
        if not EvidenceDocument.objects.filter(storage_key=key).exists():
            storage.delete(key)
    except Exception:
        logger.error("Private evidence rollback cleanup requires reconciliation.")


def _read_verified(storage, key, size, digest):
    if storage.size(key) != size:
        raise EvidenceNotFound
    with storage.open(key, mode="rb") as handle:
        content = handle.read(size + 1)
    if len(content) != size or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), digest):
        raise EvidenceNotFound
    return content


def upload_evidence(entity_id, actor, upload):
    require_upload(actor)
    storage = private_storage()
    filename, mime, content = validate_upload(upload)
    key = KEY_PREFIX + uuid.uuid4().hex
    stored_name = None
    attempted = False
    try:
        with transaction.atomic(durable=True):
            entity = Entity.objects.select_for_update().get(pk=entity_id)
            if storage.exists(key):
                raise EvidenceUnavailable("Unable to store private evidence.")
            file_obj = ContentFile(content, name=key)
            file_obj.content_type = "application/octet-stream"
            attempted = True
            stored_name = storage.save(key, file_obj)
            if stored_name != key:
                raise EvidenceUnavailable("Unable to store private evidence.")
            # Verify the actual stored object before SQL metadata commits.
            digest = hashlib.sha256(content).hexdigest()
            _read_verified(storage, key, len(content), digest)
            document = EvidenceDocument.objects.create(
                entity=entity,
                storage_key=key,
                display_name=filename,
                content_type=mime,
                size_bytes=len(content),
                sha256=digest,
                uploaded_by=actor,
                approved_public=False,
            )
            AuditLog.objects.create(
                actor=actor,
                entity=entity,
                action="evidence_upload",
                details={"evidence_id": document.pk},
            )
        return document
    except Entity.DoesNotExist:
        raise EvidenceNotFound from None
    except Exception:
        if attempted and stored_name in (None, key):
            _remove_uncommitted_object(storage, key)
        if stored_name and stored_name != key:
            # A backend that unexpectedly renamed the object may have resolved
            # a collision. Never delete the original key in that case.
            if re.fullmatch(re.escape(key) + r"_[A-Za-z0-9]{1,32}", stored_name):
                _remove_uncommitted_object(storage, stored_name)
            else:
                logger.error("Unexpected private evidence object name requires reconciliation.")
        # Do not log exception messages, object keys, filenames or file data.
        logger.error("Private evidence upload failed.")
        raise EvidenceUnavailable("Unable to store private evidence.") from None


def verified_download(document_id, actor):
    require_private_download(actor)
    storage = private_storage()
    if type(document_id) is not int or not 1 <= document_id <= 2**63 - 1:
        raise EvidenceNotFound
    try:
        document = EvidenceDocument.objects.select_related("entity").get(pk=document_id)
    except ObjectDoesNotExist:
        raise EvidenceNotFound from None
    key = document.storage_key
    if (
        not KEY_PATTERN.fullmatch(key)
        or not re.fullmatch(r"[0-9a-f]{64}", document.sha256)
        or not 0 < document.size_bytes <= MAX_EVIDENCE_BYTES
    ):
        # Legacy/unverified metadata is never automatically treated as trusted.
        raise EvidenceNotFound
    try:
        content = _read_verified(storage, key, document.size_bytes, document.sha256)
        # Reconstruct the safe attachment name, never a raw storage key.
        extension = {"text/plain": "txt", "application/pdf": "pdf"}.get(document.content_type)
        if not extension:
            raise EvidenceNotFound
        filename = _safe_display_name(document.display_name, extension)
        AuditLog.objects.create(
            actor=actor,
            entity=document.entity,
            action="evidence_download",
            details={"evidence_id": document.pk},
        )
    except Exception:
        logger.warning("Private evidence unavailable or integrity check failed.")
        raise EvidenceNotFound from None
    return filename, content
