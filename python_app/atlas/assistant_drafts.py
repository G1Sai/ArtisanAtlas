"""Signed, draft-only service identity. This endpoint accepts no browser cookies."""

import base64
import hashlib
import json
import re
import time
import uuid
from datetime import timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.conf import settings
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_variables

from .models import (
    AssistantDraftAccess,
    AssistantDraftOperation,
    AssistantOwnedDraft,
    AuditLog,
    Category,
    Entity,
    Kind,
    Passport,
)

PATH = "/staff/assistant-drafts/v1/"
MAX_BODY = 16 * 1024
MAX_WIRE_BODY = 24 * 1024
AUTH_HEADERS = ("X-Atlas-Assistant-Key", "X-Atlas-Assistant-Time", "X-Atlas-Assistant-Signature")
MAX_SKEW_SECONDS = 120
MAX_MUTATIONS_PER_MINUTE = 12
VERSION = "atlas-dot-draft-v1"


class Rejected(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


def response(data, status=200):
    result = JsonResponse(data, status=status)
    result["Cache-Control"] = "no-store, private"
    result["X-Robots-Tag"] = "noindex, nofollow"
    return result


def locking_supported():
    return connection.features.has_select_for_update


def signature_message(host, credential_id, timestamp, body_hash):
    """Canonical message: exact HTTPS destination, credential, clock and bytes."""
    return (
        f"{VERSION}\nPOST\nhttps://{host}{PATH}\n{credential_id}\n{timestamp}\n{body_hash}"
    ).encode("ascii")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON property.")
        result[key] = value
    return result


@sensitive_variables()
def signed_parts(request, wire):
    """Alternative transport for gateways that do not forward extension headers."""
    supplied = [request.headers.get(name) for name in AUTH_HEADERS]
    if any(value is not None for value in supplied):
        if any(value is None for value in supplied) or len(wire) > MAX_BODY:
            raise Rejected(401, "invalid_or_revoked_credential")
        return (*supplied, wire)
    try:
        envelope = json.loads(wire.decode("utf-8"), object_pairs_hook=unique_object)
        if set(envelope) != {"credential", "timestamp", "signature", "payload_b64"}:
            raise ValueError
        if not all(isinstance(value, str) for value in envelope.values()):
            raise ValueError
        body = base64.b64decode(envelope["payload_b64"], validate=True)
        if not 1 <= len(body) <= MAX_BODY:
            raise ValueError
        return envelope["credential"], envelope["timestamp"], envelope["signature"], body
    except (UnicodeError, ValueError, TypeError, AttributeError, RecursionError):
        raise Rejected(401, "invalid_or_revoked_credential") from None


@sensitive_variables()
def authenticate(request, credential_id, timestamp, signature_text, body_hash):
    try:
        parsed_id = uuid.UUID(credential_id)
        if str(parsed_id) != credential_id or not re.fullmatch(r"[0-9]{1,12}", timestamp):
            raise ValueError
        if abs(int(time.time()) - int(timestamp)) > MAX_SKEW_SECONDS:
            raise ValueError
        if len(signature_text) != 88:
            raise ValueError
        signature = base64.b64decode(signature_text, validate=True)
        if len(signature) != 64:
            raise ValueError
        # Row lock held through mutation; a founder's revocation serializes with it.
        credential = (
            AssistantDraftAccess.objects.select_for_update()
            .select_related("actor")
            .get(pk=parsed_id)
        )
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(credential.public_key))
        key.verify(
            signature, signature_message(request.get_host(), credential_id, timestamp, body_hash)
        )
    except (KeyError, ValueError, InvalidSignature, AssistantDraftAccess.DoesNotExist):
        raise Rejected(401, "invalid_or_revoked_credential") from None
    # Only proof of the enrolled key can receive a minimal credential-health error.
    # Neither disabled access nor an unsafe audit principal is ever authorized.
    if not credential.enabled:
        raise Rejected(401, "credential_disabled")
    actor = credential.actor
    if actor.is_active or actor.is_staff or actor.is_superuser or actor.has_usable_password():
        raise Rejected(401, "audit_principal_invalid")
    return credential


@sensitive_variables()
def validated_fields(payload):
    name = payload["name"]
    description = payload["description"]
    category_slug = payload["category"]
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name) > 200
        or "\x00" in name
        or not isinstance(description, str)
        or len(description) > 4000
        or "\x00" in description
        or (category_slug is not None and not isinstance(category_slug, str))
        or (
            isinstance(category_slug, str)
            and not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", category_slug)
        )
    ):
        raise Rejected(400, "invalid_draft_fields")
    try:
        name.encode("utf-8")
        description.encode("utf-8")
        if category_slug is not None:
            category_slug.encode("utf-8")
    except UnicodeError:
        raise Rejected(400, "invalid_draft_fields") from None
    category = None
    if category_slug is not None:
        category = Category.objects.filter(slug=category_slug, active=True).first()
        if category is None:
            raise Rejected(400, "unknown_active_category")
    return name.strip(), description.strip(), category


def draft_result(passport, entity):
    return {
        "draft_id": str(entity.pk),
        "passport_id": passport.public_id,
        "status": "draft",
        "publication_allowed": False,
        "updated_at": entity.updated_at.isoformat(),
        "admin_path": reverse("admin:complete_passport", args=[passport.pk]),
    }


@sensitive_variables()
def mutation(payload, credential, body_hash):
    operation = payload.get("operation")
    common = {"operation", "request_id", "name", "description", "category"}
    if operation == "create":
        required = common | {"kind"}
    elif operation == "update":
        required = common | {"draft_id", "expected_updated_at"}
    else:
        raise Rejected(400, "unsupported_operation")
    if set(payload) != required:
        raise Rejected(400, "unexpected_or_missing_fields")
    try:
        request_id = uuid.UUID(payload["request_id"])
        if str(request_id) != payload["request_id"]:
            raise ValueError
        if operation == "update":
            draft_id = uuid.UUID(payload["draft_id"])
            if str(draft_id) != payload["draft_id"]:
                raise ValueError
    except (AttributeError, ValueError, TypeError):
        raise Rejected(400, "invalid_identifier") from None
    prior = AssistantDraftOperation.objects.filter(
        credential=credential, request_id=request_id
    ).first()
    if prior:
        if prior.body_hash != body_hash:
            raise Rejected(409, "request_id_conflict")
        return prior.result, 200
    if (
        AssistantDraftOperation.objects.filter(
            credential=credential, created_at__gte=timezone.now() - timedelta(minutes=1)
        ).count()
        >= MAX_MUTATIONS_PER_MINUTE
    ):
        raise Rejected(429, "mutation_rate_limit")

    name, description, category = validated_fields(payload)
    if operation == "create":
        kind = payload["kind"]
        if not isinstance(kind, str) or kind not in Kind.values:
            raise Rejected(400, "invalid_entity_kind")
        entity = Entity(
            kind=kind,
            name=name,
            description=description,
            category_definition=category,
            publication_allowed=False,
        )
        entity.save(force_insert=True)
        passport = Passport.objects.create(entity=entity)
        AssistantOwnedDraft.objects.create(credential=credential, entity=entity)
        action = "assistant_draft_created"
    else:
        if not AssistantOwnedDraft.objects.filter(
            credential=credential, entity_id=draft_id
        ).exists():
            raise Rejected(404, "draft_not_found")
        # Same lock order as issuance/admin editing: entity then passport.
        entity = Entity.objects.select_for_update().get(pk=draft_id)
        passport = Passport.objects.select_for_update().get(entity=entity)
        if passport.status != Passport.Status.DRAFT or entity.publication_allowed:
            raise Rejected(409, "draft_no_longer_private_or_editable")
        if payload["expected_updated_at"] != entity.updated_at.isoformat():
            raise Rejected(409, "draft_changed")
        entity.name = name
        entity.description = description
        entity.category_definition = category
        entity.category = category.slug if category else ""
        entity.save()
        action = "assistant_draft_updated"
    AuditLog.objects.create(
        actor=credential.actor,
        entity=entity,
        passport=passport,
        action=action,
        details={"credential": str(credential.pk), "request_id": str(request_id)},
    )
    result = draft_result(passport, entity)
    AssistantDraftOperation.objects.create(
        credential=credential, request_id=request_id, body_hash=body_hash, result=result
    )
    return result, 201 if operation == "create" else 200


@csrf_exempt  # Machine-signed requests never authenticate via ambient session cookies.
@sensitive_variables()
def assistant_drafts(request):
    # Only the explicitly assigned private hosting origin, not the public edge.
    host = getattr(settings, "STAGING_HOST", "")
    if (
        not host
        or request.get_host() != host
        or not request.is_secure()
        or request.path != PATH
        or request.META.get("QUERY_STRING")
        or not locking_supported()
    ):
        return response({"error": "not_found"}, 404)
    if request.method != "POST":
        return response({"error": "method_not_allowed"}, 405)
    if request.META.get("HTTP_COOKIE"):
        return response({"error": "cookies_not_accepted"}, 400)
    if request.content_type != "application/json":
        return response({"error": "json_required"}, 415)
    try:
        declared = int(request.META.get("CONTENT_LENGTH", ""))
    except (TypeError, ValueError):
        return response({"error": "content_length_required"}, 411)
    if not 1 <= declared <= MAX_WIRE_BODY:
        return response({"error": "body_too_large_or_empty"}, 413)
    try:
        wire = request.body
        if len(wire) != declared or len(wire) > MAX_WIRE_BODY:
            raise Rejected(400, "invalid_content_length")
        credential_id, timestamp, signature, body = signed_parts(request, wire)
        digest = hashlib.sha256(body).hexdigest()
        with transaction.atomic():
            credential = authenticate(request, credential_id, timestamp, signature, digest)
            try:
                payload = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object)
            except (UnicodeError, ValueError, RecursionError):
                raise Rejected(400, "invalid_json") from None
            if not isinstance(payload, dict):
                raise Rejected(400, "invalid_json_object")
            if payload == {"operation": "catalog"}:
                return response(
                    {
                        "kinds": [{"code": code, "label": label} for code, label in Kind.choices],
                        "categories": list(
                            Category.objects.filter(active=True).values("slug", "name")[:200]
                        ),
                        "scope": "own_private_drafts_only",
                    }
                )
            result, status = mutation(payload, credential, digest)
        return response(result, status)
    except RequestDataTooBig:
        return response({"error": "body_too_large"}, 413)
    except Rejected as exc:
        return response({"error": exc.code}, exc.status)
    except (ValidationError, IntegrityError, Entity.DoesNotExist, Passport.DoesNotExist):
        return response({"error": "draft_validation_failed"}, 400)
