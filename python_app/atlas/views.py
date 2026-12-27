"""Public passport display; shared current-consent visibility for every route."""

from django.conf import settings
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import RELATIONS, AttributeValue, Claim, Kind, Passport, Relationship, batch_ancestry


def visible():
    return Passport.objects.publicly_visible().select_related(
        "entity", "entity__category_definition"
    )


@never_cache
@require_safe
def passport(request, public_id):
    p = visible().filter(public_id=public_id).first()
    if not p:
        status = (
            Passport.objects.filter(public_id=public_id).values_list("status", flat=True).first()
        )
        if status == Passport.Status.WITHDRAWN:
            return render(request, "withdrawn.html", {"noindex": True}, status=410)
        if status == Passport.Status.SUSPENDED:
            return render(
                request, "withdrawn.html", {"noindex": True, "suspended": True}, status=404
            )
        raise Http404
    edges = (
        Relationship.objects.publicly_visible()
        .filter(Q(source=p.entity) | Q(target=p.entity), kind__in=RELATIONS)
        .select_related("source__passport", "target__passport")
    )
    links = []
    for edge in edges[:200]:
        forward = edge.source_id == p.entity_id
        links.append(
            (
                RELATIONS[edge.kind][2 if forward else 3],
                edge.target if forward else edge.source,
                edge.role,
                edge.quantity,
                edge.unit,
            )
        )
    # Also navigate recorded, explicitly published input/output ancestry;
    # no duplicate relationship rows or inferred exact origin.
    if p.entity.kind in (Kind.MATERIAL_BATCH, Kind.PRODUCT_BATCH):
        linked_ids = {entity.pk for _, entity, _, _, _ in links}
        for downstream, label in [
            (False, "Recorded upstream batch"),
            (True, "Recorded downstream batch"),
        ]:
            neighbors = batch_ancestry(p.entity, reverse=downstream, public_only=True)
            for entity in neighbors.exclude(pk__in=linked_ids).select_related("passport")[:100]:
                links.append(
                    (
                        label,
                        entity,
                        "Recorded batch provenance; physical origin may not be exact.",
                        None,
                        "",
                    )
                )
                linked_ids.add(entity.pk)
    attributes = (
        AttributeValue.objects.publicly_visible()
        .filter(entity=p.entity)
        .select_related("definition", "reference__passport")
    )
    description_allowed = p.entity.permits_public_scope("description")
    claims = []
    if description_allowed:
        for claim in p.entity.claims.filter(published=True).prefetch_related("reviews"):
            status = claim.status
            if status in {Claim.Status.REVIEWED, Claim.Status.VERIFIED}:
                matching = [
                    r
                    for r in claim.reviews.all()
                    if r.outcome == status and r.evidence_id and r.reviewed_at <= timezone.now()
                ]
                if not matching:
                    status = Claim.Status.UNVERIFIED
                elif all(r.valid_until and r.valid_until <= timezone.now() for r in matching):
                    status = Claim.Status.EXPIRED
            claims.append(
                {
                    "status": Claim.Status(status).label,
                    "text": claim.text,
                    "summary": claim.public_summary,
                }
            )
    response = render(
        request,
        "passport.html",
        {
            "passport": p,
            "description": p.entity.description if description_allowed else "",
            "attributes": attributes,
            "links": links,
            "claims": claims,
            "canonical_url": settings.PUBLIC_ORIGIN.rstrip("/")
            + reverse("passport", args=[p.public_id]),
            "noindex": True,
        },
    )
    response["Cache-Control"] = "private, no-store"
    return response


@require_safe
def bimi(request):
    return FileResponse(
        (settings.BASE_DIR / "atlas" / "static" / "atlas" / "bimi.svg").open("rb"),
        content_type="image/svg+xml",
    )
