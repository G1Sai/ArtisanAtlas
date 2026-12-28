"""Public-facing routes. All dynamic listings use the shared visibility query."""

from xml.etree import ElementTree

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_safe

from .models import Category, Kind
from .views import visible

DIRECTORIES = (
    ("products", "Products", "Explore documented products and production batches.", Kind.PRODUCT),
    ("artisans", "Artisans", "Meet the makers behind published product stories.", Kind.ARTISAN),
    ("farmers", "Farmers", "Explore public agricultural producer profiles.", Kind.FARMER),
    (
        "materials",
        "Materials",
        "Explore raw materials and related material batches.",
        Kind.MATERIAL,
    ),
    (
        "suppliers",
        "Suppliers",
        "Discover documented suppliers and sourcing relationships.",
        Kind.SUPPLIER,
    ),
    (
        "villages",
        "Villages",
        "Discover documented places and the people linked to them.",
        Kind.VILLAGE,
    ),
    (
        "crafts",
        "Crafts & heritage",
        "Discover documented skills, traditions and their makers.",
        Kind.CRAFT,
    ),
    (
        "gi",
        "GI references",
        "Explore geographical indication references, not certifications.",
        Kind.GI,
    ),
)
DIRECTORY_MAP = {slug: (title, description, kind) for slug, title, description, kind in DIRECTORIES}
CATEGORY_DESCRIPTIONS = {
    Category.TEXTILES: "Discover fibre, dyes, weaving techniques and garment histories.",
    Category.WOOD: "Discover timber sources, craft practices and finishes.",
    Category.FOOD: "Explore documented ingredients, batch histories and producers.",
    Category.AGRICULTURE: "Trace crops, farm origins, harvests and agricultural materials.",
    Category.POTTERY: "Explore clay, firing techniques and ceramic traditions.",
    Category.METAL: "Discover metal compositions, techniques and makers.",
    Category.NATURAL: "Follow the sources and processing of natural products.",
    Category.OTHER: "Explore products across other industries and categories.",
}
CATEGORY_LABELS = {
    Category.AGRICULTURE: "Agricultural produce",
    Category.OTHER: "Other products",
}
INFO_PAGES = {
    "about": ("About", "A consent-led platform connecting products, people, materials and places."),
    "pricing": ("Pricing", "Introductory Artisan Atlas rates and planned passport allowances."),
    "sales": (
        "Sales & partnerships",
        "Discuss Artisan Atlas early access and institutional partnerships.",
    ),
    "contact": ("Contact", "Contact Sai Masavarapu at origin@artisanatlas.in or +91 63053 96195."),
    "impact": (
        "Community impact",
        "Community upliftment, artisan visibility and craftsmanship preservation.",
    ),
    "privacy": (
        "Privacy & consent",
        "Read the current pre-launch privacy and consent information.",
    ),
    "terms": ("Terms", "Early-access terms information and commercial availability."),
    "verification": (
        "Verification methodology",
        "Understand issuance, supporting claims and their limitations.",
    ),
}
CONTACT_OPTIONS = (
    (
        "General enquiries",
        "Artisan Atlas — general enquiry",
        "Questions about the platform or its features.",
    ),
    (
        "Sales enquiries",
        "Artisan Atlas — sales enquiry",
        "Discuss product volumes and traceability needs.",
    ),
    (
        "Enterprise quotations",
        "Artisan Atlas — enterprise quotation",
        "Discuss larger catalogues or custom work.",
    ),
    (
        "Artisan onboarding",
        "Artisan Atlas — artisan onboarding",
        "Express interest in sponsored producer access.",
    ),
    (
        "Farmer onboarding",
        "Artisan Atlas — farmer onboarding",
        "Express interest in agricultural producer access.",
    ),
    (
        "Institutional partnerships",
        "Artisan Atlas — institutional partnership",
        "Discuss collaborative initiatives and research.",
    ),
    (
        "Provenance corrections",
        "Artisan Atlas — provenance correction",
        "Include the affected passport identifier and a brief correction.",
    ),
    (
        "Consent withdrawal",
        "Artisan Atlas — consent withdrawal",
        "Identify the public record and request removal of relevant information.",
    ),
)
CONTACT_EMAIL = "origin@artisanatlas.in"


def category_cards():
    return [
        {
            "slug": item.slug,
            "name": CATEGORY_LABELS.get(item.slug, item.name),
            "description": item.description
            or CATEGORY_DESCRIPTIONS.get(item.slug, "Explore documented products."),
        }
        for item in Category.objects.filter(active=True).order_by("name")
    ]


def canonical(path):
    return settings.PUBLIC_ORIGIN.rstrip("/") + path


def page(request, template, title, description, path, context=None, noindex=False):
    values = {
        "page_title": title,
        "meta_description": description,
        "canonical_url": canonical(path),
        "noindex": noindex,
        "directory_links": DIRECTORIES,
        **(context or {}),
    }
    return render(request, template, values)


@require_safe
def home(request):
    return page(
        request,
        "home.html",
        "Every product has a story",
        "Discover the people, materials and places behind products across industries.",
        reverse("home"),
        {"category_cards": category_cards()},
    )


@require_safe
def trace(request):
    public_id = request.GET.get("id", "").strip()
    if public_id:
        if len(public_id) > 100 or "/" in public_id or "\\" in public_id:
            return page(
                request,
                "trace.html",
                "Trace a passport",
                "Find a public passport by its identifier.",
                reverse("trace"),
                {"identifier": public_id[:100], "invalid_id": True},
                noindex=True,
            )
        return redirect("passport", public_id=public_id)
    return page(
        request,
        "trace.html",
        "Trace a passport",
        "Find a public passport by its identifier.",
        reverse("trace"),
    )


@require_safe
def categories(request):
    return page(
        request,
        "categories.html",
        "Product categories",
        "Explore documented products across industries.",
        reverse("categories"),
        {"category_cards": category_cards()},
    )


@require_safe
def directory(request, directory_slug=None, category_slug=None):
    title = "Explore the atlas"
    description = "Discover interconnected public product, producer and material records."
    path = reverse("directory")
    kind = request.GET.get("kind", "")
    category = request.GET.get("category", "")
    fixed_kind = False
    if directory_slug is not None:
        if directory_slug not in DIRECTORY_MAP:
            raise Http404
        title, description, kind = DIRECTORY_MAP[directory_slug]
        path = reverse(f"directory_{directory_slug}")
        fixed_kind = True
    if category_slug is not None:
        # Keep the former Cloudflare route /categories/natural-products/ working.
        category = Category.NATURAL if category_slug == "natural-products" else category_slug
        item = Category.objects.filter(slug=category, active=True).first()
        if item is None:
            raise Http404
        title = CATEGORY_LABELS.get(category, item.name)
        description = item.description or CATEGORY_DESCRIPTIONS.get(
            category, "Explore documented products."
        )
        path = reverse("category_directory", kwargs={"category_slug": category})
    term = request.GET.get("q", "").strip()[:150]
    records = visible()
    if kind in Kind.values:
        if fixed_kind and kind == Kind.PRODUCT:
            records = records.filter(entity__kind__in=[Kind.PRODUCT, Kind.PRODUCT_BATCH])
        elif fixed_kind and kind == Kind.MATERIAL:
            records = records.filter(entity__kind__in=[Kind.MATERIAL, Kind.MATERIAL_BATCH])
        else:
            records = records.filter(entity__kind=kind)
    if category and Category.objects.filter(slug=category, active=True).exists():
        records = records.filter(entity__category=category)
        if category_slug:
            records = records.filter(entity__kind__in=[Kind.PRODUCT, Kind.PRODUCT_BATCH])
    if term:
        records = records.filter(Q(entity__name__icontains=term) | Q(public_id__iexact=term))
    pages = Paginator(records.order_by("entity__name", "public_id"), 24)
    current = pages.get_page(request.GET.get("page", 1))
    query = request.GET.copy()
    query.pop("page", None)
    response = page(
        request,
        "directory.html",
        title,
        description,
        path,
        {
            "records": current,
            "pagination": current,
            "pagination_query": query.urlencode(),
            "kinds": Kind.choices,
            "categories": category_cards(),
            "selected_kind": kind,
            "selected_category": category,
            "fixed_kind": fixed_kind,
            "fixed_category": category_slug is not None,
            "term": term,
        },
        noindex=bool(
            term or request.GET.get("kind") or request.GET.get("category") or current.number > 1
        ),
    )
    response["Cache-Control"] = "no-store"
    return response


@require_safe
def info(request, slug):
    if slug not in INFO_PAGES:
        raise Http404
    title, description = INFO_PAGES[slug]
    return page(
        request,
        f"{slug}.html",
        title,
        description,
        reverse("info", kwargs={"slug": slug}),
        {"contact_options": CONTACT_OPTIONS},
    )


@require_safe
def atlas_css(request):
    return redirect("/static/atlas/site.css", permanent=True)


@require_safe
def robots(request):
    content = (
        "User-agent: *\nDisallow: /admin/\nDisallow: /admin-qr/\nDisallow: /admin-setup/\nDisallow: /staff/evidence/\n"
        f"Sitemap: {canonical(reverse('sitemap'))}\n"
    )
    return HttpResponse(content, content_type="text/plain; charset=utf-8")


@require_safe
def sitemap(request):
    root = ElementTree.Element("urlset", {"xmlns": "http://www.sitemaps.org/schemas/sitemap/0.9"})
    paths = [reverse(name) for name in ("home", "trace", "directory", "categories")]
    paths += [reverse("info", kwargs={"slug": slug}) for slug in INFO_PAGES]
    paths += [reverse(f"directory_{slug}") for slug in DIRECTORY_MAP]
    paths += [
        reverse("category_directory", kwargs={"category_slug": category})
        for category in Category.objects.filter(active=True).values_list("slug", flat=True)
    ]
    # Sitemap indexes only public discovery surfaces. Individual passports remain
    # discoverable through those surfaces, and are excluded from persistent search
    # engine sitemaps until structured consent/indexing rules are implemented.
    for path in paths:
        url = ElementTree.SubElement(root, "url")
        ElementTree.SubElement(url, "loc").text = canonical(path)
    response = HttpResponse(
        ElementTree.tostring(root, encoding="utf-8", xml_declaration=True),
        content_type="application/xml; charset=utf-8",
    )
    response["Cache-Control"] = "no-store"
    return response
