"""Bounded, private CSV import/export. No network or outreach operations."""

import csv
import io
import unicodedata

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from atlas.security_policy import require_staff_permission

from .models import CRMEvent, Prospect, duplicate_prospect, normalize, normalize_registration

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 2000
FIELDS = (
    "institution_name",
    "institution_type",
    "country",
    "state",
    "district",
    "city_or_village",
    "postal_code",
    "cluster",
    "registration_identifier",
    "registration_source",
    "data_as_of",
    "categories",
    "gi_product",
    "gi_reference",
    "institution_source",
    "gi_source",
    "producer_estimate",
    "passport_estimate",
    "estimate_basis",
    "estimate_source",
    "website",
    "public_email",
    "public_phone",
    "decision_maker_name",
    "decision_maker_title",
    "contact_source",
    "decision_maker_source",
    "contact_qualification_notes",
    "alternative_contact_routes",
    "verified_on",
    "score",
    "score_basis",
    "next_action",
    "next_action_on",
    "notes",
)


def guard(actor, permission):
    require_staff_permission(actor, "founding_network." + permission)


def spreadsheet_safe(value):
    if value is None:
        return ""
    value = str(value)
    # Leading whitespace/control/format characters must not disguise formulas.
    visible = unicodedata.normalize("NFKC", value)
    visible = visible.lstrip()
    while visible and unicodedata.category(visible[0]).startswith("C"):
        visible = visible[1:].lstrip()
    if not visible or visible[0] in "=+-@" or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def export_records(actor, queryset):
    guard(actor, "view_prospect")
    guard(actor, "export_prospect")
    rows = list(queryset.order_by("pk")[: MAX_ROWS + 1])
    if len(rows) > MAX_ROWS:
        raise ValidationError("Select at most 2,000 records.")
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow((*FIELDS, "status", "owner"))
    for row in rows:
        writer.writerow(
            [spreadsheet_safe(getattr(row, key)) for key in FIELDS]
            + [
                spreadsheet_safe(row.status),
                spreadsheet_safe(row.owner.get_username() if row.owner_id else ""),
            ]
        )
    CRMEvent.objects.create(actor=actor, action="csv_export", count=len(rows))
    return out.getvalue()


def _decode(upload):
    if not 0 < upload.size <= MAX_BYTES:
        raise ValidationError("CSV must be at most 2 MiB.")
    data = bytearray()
    for chunk in upload.chunks():
        if len(data) + len(chunk) > MAX_BYTES:
            raise ValidationError("CSV is too large.")
        data.extend(chunk)
    if len(data) != upload.size:
        raise ValidationError("CSV size mismatch.")
    try:
        return bytes(data).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValidationError("Use UTF-8 CSV.") from None


def _row_fields(row, number):
    if None in row or any(value is None for value in row.values()):
        raise ValidationError(f"Row {number}: incorrect column count.")
    result = {}
    for key in FIELDS:
        value = row[key].strip()
        if any(unicodedata.category(c).startswith("C") and c not in "\n\t\r" for c in value):
            raise ValidationError(f"Row {number}: unsupported control character.")
        if key in {"producer_estimate", "passport_estimate", "score"}:
            if value and (not value.isascii() or not value.isdecimal() or len(value) > 9):
                raise ValidationError(f"Row {number}: invalid number.")
            result[key] = int(value) if value else (0 if key == "score" else None)
        elif key in {"verified_on", "data_as_of", "next_action_on"}:
            result[key] = value or None
        elif key == "public_phone" and value.startswith("'+"):
            result[key] = value[1:]
        else:
            if value.startswith(("=", "+", "-", "@")) and key != "public_phone":
                raise ValidationError(f"Row {number}: formula-like value is not accepted.")
            result[key] = value
    return result


def import_records(actor, upload):
    guard(actor, "add_prospect")
    guard(actor, "import_prospect")
    text = _decode(upload)
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    try:
        if tuple(reader.fieldnames or ()) not in (FIELDS, (*FIELDS, "status", "owner")):
            raise ValidationError(
                "CSV header must match the provided template; status and owner are never imported."
            )
        created = skipped = 0
        with transaction.atomic():
            for index, row in enumerate(reader, 2):
                if index > MAX_ROWS + 1:
                    raise ValidationError("CSV has more than 2,000 rows.")
                fields = _row_fields(row, index)
                prospect = Prospect(**fields, owner=actor, status=Prospect.Status.RESEARCH)
                key = normalize(prospect.institution_name)
                location = "|".join(
                    map(
                        normalize,
                        (
                            prospect.country,
                            prospect.state,
                            prospect.district,
                            prospect.city_or_village,
                        ),
                    )
                )
                if duplicate_prospect(
                    key, location, normalize_registration(prospect.registration_identifier)
                ).exists():
                    skipped += 1
                    continue
                try:
                    # Savepoint prevents a concurrent uniqueness error from
                    # poisoning the whole transaction. Never overwrite rows.
                    with transaction.atomic():
                        prospect.save()
                except ValidationError:
                    raise ValidationError(
                        f"Row {index}: invalid record; review required fields, sources and dates."
                    ) from None
                except IntegrityError:
                    if duplicate_prospect(
                        key, location, normalize_registration(prospect.registration_identifier)
                    ).exists():
                        skipped += 1
                        continue
                    raise ValidationError(f"Row {index}: invalid database fields.") from None
                created += 1
            CRMEvent.objects.create(actor=actor, action="csv_import", count=created)
    except csv.Error:
        raise ValidationError("Malformed CSV.") from None
    return created, skipped
