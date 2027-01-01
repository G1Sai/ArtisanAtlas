"""Regression coverage for public discovery and commercial information."""

from html.parser import HTMLParser
from xml.etree import ElementTree

from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Category, Entity, Kind, Passport
from .test_helpers import grant_consent, revoke_consent


class StructureParser(HTMLParser):
    """Small structural smoke check; not a full WCAG conformance audit."""

    def __init__(self):
        super().__init__()
        self.headings = []
        self.images = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "h1":
            self.headings.append(tag)
        if tag == "img":
            self.images.append(attrs)
        if tag == "a":
            self.links.append(attrs)


@override_settings(SECURE_SSL_REDIRECT=False, PUBLIC_ORIGIN="https://artisanatlas.in")
class PublicPagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        def passport(kind, name, category="", consent=False, status=Passport.Status.PUBLISHED):
            entity = Entity.objects.create(kind=kind, name=name, category=category, consent=consent)
            if consent:
                grant_consent(entity)
            return Passport.objects.create(entity=entity, status=status)

        cls.product = passport(Kind.PRODUCT, "Public wood sample", Category.WOOD)
        cls.food = passport(Kind.PRODUCT_BATCH, "Public food batch", Category.FOOD)
        cls.draft = passport(
            Kind.PRODUCT, "Private draft", Category.WOOD, status=Passport.Status.DRAFT
        )
        cls.artisan = passport(Kind.ARTISAN, "Consenting artisan", consent=True)
        cls.private_artisan = passport(Kind.ARTISAN, "Nonconsenting artisan")
        cls.material = passport(Kind.MATERIAL_BATCH, "Published cotton batch")
        cls.withdrawn = passport(
            Kind.PRODUCT,
            "Restricted withdrawn record",
            Category.WOOD,
            status=Passport.Status.WITHDRAWN,
        )

    def test_public_routes_and_accessible_structure(self):
        routes = [
            "/",
            "/about/",
            "/trace/",
            "/atlas/",
            "/products/",
            "/artisans/",
            "/farmers/",
            "/materials/",
            "/suppliers/",
            "/villages/",
            "/crafts/",
            "/gi/",
            "/categories/",
            "/categories/food/",
            "/categories/natural-products/",
            "/impact/",
            "/pricing/",
            "/sales/",
            "/contact/",
            "/privacy/",
            "/terms/",
            "/verification/",
        ]
        for url in routes:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, '<meta name="viewport"')
                self.assertContains(response, 'href="#main-content"')
                self.assertContains(response, 'id="main-content"')
                self.assertContains(response, '<link rel="canonical"')
                parser = StructureParser()
                parser.feed(response.content.decode())
                self.assertEqual(len(parser.headings), 1)
                self.assertTrue(all("alt" in image for image in parser.images))
                self.assertTrue(all(link.get("href") for link in parser.links))

    def test_discovery_filters_do_not_include_private_records(self):
        response = self.client.get("/products/")
        self.assertContains(response, "Public wood sample")
        self.assertContains(response, "Public food batch")
        self.assertNotContains(response, "Private draft")
        self.assertNotContains(response, "Restricted withdrawn record")
        self.assertNotContains(response, "Consenting artisan")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertContains(self.client.get("/materials/"), "Published cotton batch")
        self.assertContains(self.client.get("/artisans/"), "Consenting artisan")
        self.assertNotContains(self.client.get("/artisans/"), "Nonconsenting artisan")
        response = self.client.get("/categories/woodcraft/")
        self.assertContains(response, "Public wood sample")
        self.assertNotContains(response, "Public food batch")
        response = self.client.get("/atlas/", {"q": self.food.public_id})
        self.assertContains(response, "Public food batch")
        self.assertNotContains(response, "Public wood sample")
        self.assertContains(response, 'name="robots" content="noindex,follow"')

    def test_consent_change_removes_directory_result(self):
        entity = self.artisan.entity
        revoke_consent(entity)
        self.assertNotContains(self.client.get("/artisans/"), "Consenting artisan")

    def test_trace_and_legacy_passport_routes(self):
        canonical = reverse("passport", args=[self.product.public_id])
        response = self.client.get("/trace/", {"id": self.product.public_id})
        self.assertRedirects(response, canonical)
        self.assertContains(
            self.client.get(f"/passport/{self.product.public_id}/"), "Public wood sample"
        )
        response = self.client.get(canonical)
        self.assertContains(response, f'href="https://artisanatlas.in{canonical}"')
        response = self.client.get("/trace/", {"id": "//outside.example"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter a valid passport identifier")
        self.assertEqual(
            self.client.get(reverse("passport", args=[self.draft.public_id])).status_code, 404
        )
        response = self.client.get(reverse("passport", args=[self.withdrawn.public_id]))
        self.assertContains(response, "Passport withdrawn", status_code=410)
        self.assertNotContains(response, "Restricted withdrawn record", status_code=410)

    def test_accurate_prices_and_contact_topics(self):
        pricing = self.client.get("/pricing/")
        for text in (
            "₹199",
            "₹1,990/year",
            "₹799",
            "₹7,990/year",
            "₹2,499",
            "₹24,990/year",
            "10 active",
            "50 active",
            "300 active",
            "1,500 active",
            "three team members",
            "ten team members",
            "not yet available",
            "Linked producer, supplier and material profiles do not count separately",
        ):
            self.assertContains(pricing, text)
        contact = self.client.get("/contact/")
        for text in (
            "Sai Masavarapu",
            "origin@artisanatlas.in",
            "Telephone:",
            "+91 63053 96195",
            'href="tel:+916305396195"',
            'href="mailto:origin@artisanatlas.in"',
            'href="/enquire/?purpose=general"',
            'href="/enquire/?purpose=correction"',
            'href="/enquire/?purpose=consent-withdrawal"',
        ):
            self.assertContains(contact, text)
        self.assertNotContains(contact, "<form")
        self.assertNotContains(contact, "To be added later")
        for path in ("/", "/pricing/", "/sales/", "/privacy/", "/terms/", "/impact/", "/verification/"):
            response = self.client.get(path)
            for filler in ("pre-launch", "when implemented", "must first be implemented", "target verification framework", "production terms of use remain subject"):
                self.assertNotContains(response, filler)
            self.assertContains(response, 'href="/enquire/')
        for path in ("/", "/pricing/", "/sales/", "/terms/", "/privacy/", "/products/"):
            response = self.client.get(path)
            self.assertContains(response, 'href="tel:+916305396195"')
            self.assertContains(response, 'href="mailto:origin@artisanatlas.in"')

    def test_marketing_metadata_and_record_discovery_noindex(self):
        self.assertContains(self.client.get("/"), "Digital Product Passports &amp; Product Provenance")
        self.assertContains(self.client.get("/about/"), 'property="og:title"')
        for path in ("/atlas/", "/products/", "/categories/", "/trace/"):
            self.assertContains(self.client.get(path), 'name="robots" content="noindex,follow"')

    def test_public_sitemap_and_robots_use_configured_origin(self):
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        urls = [
            e.text
            for e in ElementTree.fromstring(response.content).iter(
                "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
            )
        ]
        self.assertIn("https://artisanatlas.in/", urls)
        self.assertIn("https://artisanatlas.in/about/", urls)
        self.assertNotIn("https://artisanatlas.in/categories/food/", urls)
        self.assertNotIn("https://artisanatlas.in/products/", urls)
        self.assertTrue(all(url.startswith("https://artisanatlas.in/") for url in urls))
        self.assertFalse(
            any(
                "/admin/" in url or self.draft.public_id in url or self.withdrawn.public_id in url
                for url in urls
            )
        )
        robots = self.client.get("/robots.txt")
        self.assertContains(robots, "Disallow: /admin/")
        self.assertContains(robots, "Sitemap: https://artisanatlas.in/sitemap.xml")

    def test_unknown_routes_and_unsupported_method(self):
        self.assertContains(self.client.get("/missing-page/"), "Record not found", status_code=404)
        self.assertEqual(self.client.get("/categories/not-a-category/").status_code, 404)
        self.assertEqual(self.client.post("/contact/").status_code, 405)
