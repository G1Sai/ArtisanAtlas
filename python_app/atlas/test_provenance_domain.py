from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from .models import (
    AttributeDefinition,
    AttributeValue,
    Category,
    Claim,
    ConsentRecord,
    Entity,
    EventInput,
    EventOutput,
    EvidenceDocument,
    GIRegistration,
    Kind,
    MaterialBatch,
    Passport,
    PassportIssuance,
    PassportVersion,
    Product,
    ProvenanceEvent,
    Relationship,
    TraceabilityBasis,
    VerificationRecord,
    batch_ancestry,
    validate_required_attributes,
)


class ProvenanceDomainTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor = get_user_model().objects.create_user("domain-reviewer")
        cls.food = Category.objects.get(slug="food")

    def entity(self, kind, name, **kwargs):
        if kind in {Kind.PRODUCT, Kind.PRODUCT_BATCH}:
            kwargs.setdefault("category_definition", self.food)
        return Entity.objects.create(kind=kind, name=name, **kwargs)

    def batch(self, name, quantity="10"):
        entity = self.entity(Kind.MATERIAL_BATCH, name)
        MaterialBatch.objects.create(entity=entity, batch_number=name, quantity=quantity, unit="kg")
        return entity

    def event(self, kind=ProvenanceEvent.Type.TRANSFORM, **kwargs):
        return ProvenanceEvent.objects.create(
            event_type=kind, recorded_by=self.actor, basis=TraceabilityBasis.MASS_BALANCE, **kwargs
        )

    def permit(self, entity, scope):
        return ConsentRecord.objects.create(
            subject=entity,
            scope=scope,
            grantor_name="Recorded grantor",
            purpose="Public passport publication",
            evidence_reference="Test consent reference",
            recorded_by=self.actor,
        )

    def published(self, entity):
        # Model-layer fixtures; lifecycle permissions tested in services.
        return Passport.objects.create(entity=entity, status=Passport.Status.PUBLISHED)

    def test_catalogue_and_dynamic_category(self):
        self.assertEqual(Category.objects.count(), 8)
        custom = Category.objects.create(slug="made-to-order", name="Made to order")
        entity = Entity.objects.create(kind=Kind.PRODUCT, name="Test", category_definition=custom)
        self.assertEqual(entity.category, custom.slug)
        legacy = Entity.objects.create(kind=Kind.PRODUCT, name="Legacy", category=Category.WOOD)
        self.assertEqual(legacy.category_definition.slug, Category.WOOD)
        self.assertTrue(self.food.definitions.filter(key="allergens").exists())
        self.assertFalse(custom.definitions.exists())

    def test_type_and_category_validation(self):
        with self.assertRaises(ValidationError):
            Entity.objects.create(kind=Kind.PRODUCT, name="Missing category")
        artisan = self.entity(Kind.ARTISAN, "Artisan")
        with self.assertRaises(ValidationError):
            Product.objects.create(entity=artisan)
        artisan.kind = Kind.FARMER
        with self.assertRaises(ValidationError):
            artisan.save()

    def test_configurable_attributes(self):
        entity = self.entity(Kind.PRODUCT, "Food")

        def define(key, kind, **kwargs):
            return AttributeDefinition.objects.create(
                category=self.food, key=key, label=key.title(), field_type=kind, **kwargs
            )

        quantity = define(
            "mass", "measurement", options=["kg"], rules={"minimum": "0.001"}, required=True
        )
        with self.assertRaises(ValidationError):
            validate_required_attributes(entity)
        with self.assertRaises(ValidationError):
            AttributeValue.objects.create(
                entity=entity, definition=quantity, value={"amount": 1.2, "unit": "kg"}
            )
        with self.assertRaises(ValidationError):
            AttributeValue.objects.create(
                entity=entity, definition=quantity, value={"amount": "0.5", "unit": "litre"}
            )
        value = AttributeValue.objects.create(
            entity=entity, definition=quantity, value={"amount": "0.012345", "unit": "kg"}
        )
        validate_required_attributes(entity)
        self.assertEqual(value.value["amount"], "0.012345")
        with self.assertRaises(ValidationError):
            AttributeValue.objects.create(
                entity=entity, definition=quantity, value={"amount": "2", "unit": "kg"}
            )
        selection = define("test-options", "multiple", options=["a", "b"])
        with self.assertRaises(ValidationError):
            AttributeValue.objects.create(entity=entity, definition=selection, value=["a", "a"])
        boolean = define("test-boolean", "boolean")
        with self.assertRaises(ValidationError):
            AttributeValue.objects.create(entity=entity, definition=boolean, value=1)
        date_definition = define("test-date", "date")
        with self.assertRaises(ValidationError):
            AttributeValue.objects.create(
                entity=entity, definition=date_definition, value="2026-02-30"
            )
        source = define("test-reference", "reference", rules={"target_kinds": [Kind.FARM]})
        with self.assertRaises(ValidationError):
            AttributeValue.objects.create(entity=entity, definition=source, reference=entity)
        farm = self.entity(Kind.FARM, "Farm")
        self.assertEqual(
            AttributeValue.objects.create(
                entity=entity, definition=source, reference=farm
            ).reference,
            farm,
        )
        other = Category.objects.get(slug="woodcraft")
        with self.assertRaises(ValidationError):
            AttributeValue.objects.create(
                entity=Entity.objects.create(
                    kind=Kind.PRODUCT, name="Wood", category_definition=other
                ),
                definition=boolean,
                value=True,
            )

    def test_typed_relationships_and_reverse(self):
        product = self.entity(Kind.PRODUCT, "Product")
        a = self.entity(Kind.ARTISAN, "Maker")
        b = self.entity(Kind.FARMER, "Farmer")
        one = self.batch("one")
        two = self.batch("two")
        for target in (a, b):
            Relationship.objects.create(source=product, target=target, kind="produced_by")
        for target in (one, two):
            Relationship.objects.create(source=product, target=target, kind="contains")
        self.assertEqual(product.outgoing.count(), 4)
        self.assertEqual(one.incoming.get().source, product)
        with self.assertRaises(ValidationError):
            Relationship.objects.create(source=one, target=product, kind="contains")
        with self.assertRaises(ValidationError):
            Relationship.objects.create(source=product, target=one, kind="contains")
        with self.assertRaises(ValidationError):
            Relationship.objects.create(source=one, target=one, kind="derived_from")
        with self.assertRaises(ValidationError):
            Relationship.objects.create(source=product, target=two, kind="contains", quantity=1)

    def test_direct_and_event_cycle_validation(self):
        first, second, third = [self.batch(name) for name in ("first", "second", "third")]
        Relationship.objects.create(source=second, target=first, kind="derived_from")
        event = self.event()
        EventInput.objects.create(event=event, batch=second, quantity=2, unit="kg")
        EventOutput.objects.create(event=event, batch=third, quantity=10, unit="kg")
        with self.assertRaises(ValidationError):
            Relationship.objects.create(source=first, target=third, kind="derived_from")
        reverse = self.event()
        EventInput.objects.create(event=reverse, batch=third, quantity=1, unit="kg")
        with self.assertRaises(ValidationError):
            EventOutput.objects.create(event=reverse, batch=first, quantity=10, unit="kg")

    def test_event_quantity_and_recording(self):
        a, b, c = self.batch("a", "10"), self.batch("b", "6"), self.batch("c", "4")
        event = self.event(ProvenanceEvent.Type.SPLIT)
        EventInput.objects.create(event=event, batch=a, quantity=Decimal("10"), unit="kg")
        EventOutput.objects.create(event=event, batch=b, quantity=Decimal("6"), unit="kg")
        event.status = event.Status.RECORDED
        with self.assertRaises(ValidationError):
            event.save()
        event.status = event.Status.DRAFT
        EventOutput.objects.create(event=event, batch=c, quantity=Decimal("4"), unit="kg")
        event.status = event.Status.RECORDED
        event.save()
        self.assertCountEqual(batch_ancestry(a, reverse=True), [b, c])
        self.assertEqual(list(batch_ancestry(b)), [a])
        second = self.event()
        with self.assertRaises(ValidationError):
            EventInput.objects.create(event=second, batch=a, quantity=1, unit="kg")
        with self.assertRaises(ValidationError):
            EventInput.objects.create(event=second, batch=b, quantity=1, unit="g")
        with self.assertRaises(ValidationError):
            EventInput.objects.create(event=event, batch=b, quantity=1, unit="kg")
        with self.assertRaises(ValidationError):
            self.event(idempotency_key=event.idempotency_key)
        record = MaterialBatch.objects.get(entity=a)
        record.quantity = Decimal("9")
        with self.assertRaises(ValidationError):
            record.save()

    def test_public_visibility_and_consent_scope(self):
        product = self.entity(Kind.PRODUCT, "Product")
        artisan = self.entity(Kind.ARTISAN, "Maker", consent=True)
        self.published(product)
        self.published(artisan)
        edge = Relationship.objects.create(
            source=product, target=artisan, kind="produced_by", published=True
        )
        self.assertNotIn(
            artisan.pk, Passport.objects.publicly_visible().values_list("entity_id", flat=True)
        )
        identity = self.permit(artisan, "identity")
        self.assertTrue(Passport.objects.publicly_visible().filter(entity=artisan).exists())
        self.assertFalse(Relationship.objects.publicly_visible().filter(pk=edge.pk).exists())
        self.permit(artisan, "relationships")
        self.assertTrue(Relationship.objects.publicly_visible().filter(pk=edge.pk).exists())
        identity.withdrawn_at = timezone.now()
        identity.save()
        self.assertFalse(Passport.objects.publicly_visible().filter(entity=artisan).exists())
        self.assertFalse(Relationship.objects.publicly_visible().filter(pk=edge.pk).exists())
        identity.withdrawn_at = None
        with self.assertRaises(ValidationError):
            identity.save()

    def test_public_attributes_require_two_levels(self):
        entity = self.entity(Kind.PRODUCT, "Product")
        self.published(entity)
        definition = AttributeDefinition.objects.create(
            category=self.food, key="label", label="Label", field_type="text", public=False
        )
        with self.assertRaises(ValidationError):
            AttributeValue.objects.create(
                entity=entity, definition=definition, value="private", public=True
            )
        definition.public = True
        definition.save()
        value = AttributeValue.objects.create(
            entity=entity, definition=definition, value="Approved", public=True
        )
        self.assertIn(value, AttributeValue.objects.publicly_visible())
        entity.publication_allowed = False
        entity.save()
        self.assertNotIn(value, AttributeValue.objects.publicly_visible())

    def test_identifiers_versions_and_permissions(self):
        entity = self.entity(Kind.PRODUCT, "Product")
        passport = self.published(entity)
        version = PassportVersion.objects.create(
            passport=passport, version=1, created_by=self.actor, snapshot={"name": entity.name}
        )
        with self.assertRaises(ValidationError):
            PassportVersion.objects.create(
                passport=passport, version=1, created_by=self.actor, snapshot={"name": entity.name}
            )
        version.snapshot = {"changed": True}
        with self.assertRaises(ValidationError):
            version.save()
        issued = PassportIssuance.objects.create(passport=passport, issued_by=self.actor)
        with self.assertRaises(ValidationError):
            PassportIssuance.objects.create(passport=passport, issued_by=self.actor)
        self.assertIsNotNone(issued.idempotency_key)
        passport.status = Passport.Status.WITHDRAWN
        passport.save()
        passport.status = Passport.Status.PUBLISHED
        with self.assertRaises(ValidationError):
            passport.save()
        with self.assertRaises(ValidationError):
            passport.delete()
        perms = Permission.objects.filter(content_type__app_label="atlas").values_list(
            "codename", flat=True
        )
        for permission in (
            "issue_passport",
            "withdraw_passport",
            "review_passport",
            "suspend_passport",
            "export_passport",
            "review_claim",
            "manage_consent",
            "view_private_evidence",
        ):
            self.assertIn(permission, perms)

    def test_review_requires_evidence_and_valid_metadata(self):
        entity = self.entity(Kind.GI, "GI")
        GIRegistration.objects.create(
            entity=entity, jurisdiction="India", registration_number="test"
        )
        claim = Claim.objects.create(entity=entity, text="Test claim")
        with self.assertRaises(ValidationError):
            EvidenceDocument.objects.create(
                entity=entity,
                storage_key="../bad",
                display_name="file",
                content_type="application/pdf",
                size_bytes=50,
                uploaded_by=self.actor,
            )
        evidence = EvidenceDocument.objects.create(
            entity=entity,
            storage_key="private/record.pdf",
            display_name="record.pdf",
            content_type="application/pdf",
            size_bytes=100,
            uploaded_by=self.actor,
        )
        self.assertFalse(evidence.approved_public)
        with self.assertRaises(ValidationError):
            VerificationRecord.objects.create(
                claim=claim,
                reviewer=self.actor,
                method="Review",
                scope="Document",
                outcome=Claim.Status.REVIEWED,
            )
        record = VerificationRecord.objects.create(
            claim=claim,
            reviewer=self.actor,
            method="Review",
            scope="Document",
            outcome=Claim.Status.REVIEWED,
            evidence=evidence,
        )
        self.assertEqual(record.claim, claim)

    def test_database_check_and_unique_constraints(self):
        first, second = self.batch("batch-one"), self.batch("batch-two")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Relationship.objects.bulk_create(
                [Relationship(source=first, target=first, kind="derived_from")]
            )
        Relationship.objects.create(source=first, target=second, kind="derived_from")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Relationship.objects.bulk_create(
                [Relationship(source=first, target=second, kind="derived_from")]
            )

    def test_public_production_event_navigation_both_directions(self):
        a, b = self.batch("upstream batch"), self.batch("downstream batch")
        p_a, p_b = self.published(a), self.published(b)
        event = self.event()
        EventInput.objects.create(event=event, batch=a, quantity=10, unit="kg")
        EventOutput.objects.create(event=event, batch=b, quantity=10, unit="kg")
        event.status = event.Status.RECORDED
        event.save()
        self.assertNotContains(self.client.get(f"/p/{p_a.public_id}/"), "downstream batch")
        event.published = True
        event.save()
        self.assertContains(self.client.get(f"/p/{p_a.public_id}/"), "downstream batch")
        self.assertContains(self.client.get(f"/p/{p_b.public_id}/"), "upstream batch")
        b.publication_allowed = False
        b.save()
        self.assertNotContains(self.client.get(f"/p/{p_a.public_id}/"), "downstream batch")
