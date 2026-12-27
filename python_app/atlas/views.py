import io
import qrcode
import qrcode.image.svg
from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_safe
from .models import Entity, Passport, Relationship, Kind, Category, RELATIONS

def visible():
    return Passport.objects.filter(status=Passport.Status.PUBLISHED).exclude(Q(entity__kind__in=[Kind.ARTISAN,Kind.FARMER]) & Q(entity__consent=False)).select_related("entity")
@require_safe
def home(request): return render(request,"home.html")
@require_safe
def directory(request):
    qs=visible()
    kind=request.GET.get("kind","")
    category=request.GET.get("category","")
    term=request.GET.get("q","")[:150]
    if kind in Kind.values: qs=qs.filter(entity__kind=kind)
    if category in Category.values: qs=qs.filter(entity__category=category)
    if term: qs=qs.filter(Q(entity__name__icontains=term)|Q(public_id__iexact=term))
    return render(request,"directory.html",{"records":qs.order_by("entity__name")[:100],"kinds":Kind.choices,"categories":Category.choices,"term":term})
@require_safe
def passport(request,public_id):
    p=visible().filter(public_id=public_id).first()
    if not p:
        if Passport.objects.filter(public_id=public_id,status=Passport.Status.WITHDRAWN).exists():
            return render(request,"withdrawn.html",status=410)
        raise Http404
    ids=visible().values("entity_id")
    edges=Relationship.objects.filter(published=True,source_id__in=ids,target_id__in=ids).filter(Q(source=p.entity)|Q(target=p.entity)).select_related("source__passport","target__passport")
    links=[]
    for edge in edges[:200]:
        forward=edge.source_id==p.entity_id
        links.append((RELATIONS[edge.kind][2 if forward else 3],edge.target if forward else edge.source,edge.role,edge.quantity,edge.unit))
    response=render(request,"passport.html",{"passport":p,"links":links,"claims":p.entity.claims.filter(published=True)})
    response["Cache-Control"]="no-store"
    return response
@staff_member_required
@require_safe
def qr(request,public_id):
    if not request.user.has_perm("atlas.view_passport"): raise PermissionDenied
    p=get_object_or_404(visible(),public_id=public_id)
    url=settings.PUBLIC_ORIGIN+reverse("passport",args=[p.public_id])
    image=qrcode.make(url,image_factory=qrcode.image.svg.SvgPathImage,border=4,error_correction=qrcode.constants.ERROR_CORRECT_M)
    buf=io.BytesIO()
    image.save(buf)
    response=HttpResponse(buf.getvalue(),content_type="image/svg+xml")
    response["Content-Disposition"]=f'attachment; filename="{p.public_id}.svg"'
    response["Cache-Control"]="no-store"
    return response
@require_safe
def info(request,slug):
    if slug not in ("pricing","sales","contact","impact","privacy","verification"): raise Http404
    return render(request,slug+".html")
