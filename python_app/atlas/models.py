import re
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Exists, F, OuterRef, Q, Sum
from django.utils import timezone


class Kind(models.TextChoices):
    PRODUCT = "PRD", "Product"
    PRODUCT_BATCH = "PBT", "Product batch"
    ARTISAN = "ART", "Artisan"
    FARMER = "FRM", "Farmer"
    MATERIAL = "MAT", "Material"
    MATERIAL_BATCH = "MBT", "Material batch"
    SUPPLIER = "SUP", "Supplier"
    VILLAGE = "VIL", "Village"
    FARM = "FAR", "Farm"
    CRAFT = "CRF", "Craft"
    GI = "GIR", "GI reference"
    BUSINESS = "BIZ", "Business"
    FACILITY = "FAC", "Facility"
    COLLECTIVE = "COL", "Collective"
    LOCATION = "LOC", "Location"
    ORGANISATION = "ORG", "Organisation"
    HERITAGE = "HER", "Cultural heritage"


class BuiltinCategory(models.TextChoices):
    TEXTILES = "textiles", "Textiles and apparel"
    WOOD = "woodcraft", "Woodcraft and furniture"
    FOOD = "food", "Food and beverages"
    POTTERY = "pottery", "Pottery and ceramics"
    METAL = "metalcraft", "Metalcraft and jewellery"
    AGRICULTURE = "agriculture", "Agricultural produce"
    NATURAL = "natural", "Natural products"
    OTHER = "other", "Other products"


class Category(models.Model):
    # Retain the legacy constants consumed by the existing views and imports.
    TEXTILES = BuiltinCategory.TEXTILES
    WOOD = BuiltinCategory.WOOD
    FOOD = BuiltinCategory.FOOD
    POTTERY = BuiltinCategory.POTTERY
    METAL = BuiltinCategory.METAL
    AGRICULTURE = BuiltinCategory.AGRICULTURE
    NATURAL = BuiltinCategory.NATURAL
    OTHER = BuiltinCategory.OTHER
    choices = BuiltinCategory.choices
    values = BuiltinCategory.values

    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.pk and Category.objects.filter(pk=self.pk).exclude(slug=self.slug).exists():
            raise ValidationError({"slug": "Category slug cannot change after creation."})
        self.full_clean()
        super().save(*args, **kwargs)


class Entity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=3, choices=Kind.choices)
    name = models.CharField(max_length=200)
    description = models.TextField(
        blank=True, help_text="Public description only. Do not enter private evidence."
    )
    category = models.CharField(max_length=80, blank=True, editable=False)
    category_definition = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="entities", null=True, blank=True
    )
    publication_allowed = models.BooleanField(default=True)
    consent_required = models.BooleanField(default=False)
    attributes = models.JSONField(
        default=dict,
        blank=True,
        help_text="Public category attributes only; values must be strings.",
    )
    consent = models.BooleanField(
        default=False, help_text="Legacy flag; not proof of structured consent."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=Kind.values), name="entity_valid_kind")
        ]
        indexes = [
            models.Index(fields=["kind", "publication_allowed"]),
            models.Index(fields=["category_definition", "kind"]),
        ]

    def __str__(self):
        return self.name

    @property
    def needs_consent(self):
        return (
            self.consent_required
            or self.kind in {Kind.ARTISAN, Kind.FARMER}
            or ConsentRecord.objects.filter(subject_id=self.pk).exists()
        )

    def permits_public_scope(self, scope):
        if not self.publication_allowed:
            return False
        if not self.needs_consent:
            return True
        active = ConsentRecord.objects
        return (
            active.active("identity").filter(subject=self).exists()
            and active.active(scope).filter(subject=self).exists()
        )

    def clean(self):
        if not isinstance(self.attributes, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in self.attributes.items()
        ):
            raise ValidationError(
                {"attributes": "Use a JSON object containing string values only."}
            )
        # category is the compatibility slug for existing URLs. The FK is the
        # authoritative category and existing callers can still pass a slug.
        if self.category_definition_id:
            self.category = self.category_definition.slug
        elif self.category:
            self.category_definition = Category.objects.filter(slug=self.category).first()
            if self.category_definition is None:
                raise ValidationError({"category_definition": "Choose a defined category."})
        if (
            self._state.adding
            and self.category_definition_id
            and not self.category_definition.active
        ):
            raise ValidationError({"category_definition": "Choose an active category."})
        if self.kind in (Kind.PRODUCT, Kind.PRODUCT_BATCH) and not self.category_definition_id:
            raise ValidationError({"category_definition": "Choose a product category."})
        if self.pk and Entity.objects.filter(pk=self.pk).exclude(kind=self.kind).exists():
            raise ValidationError({"kind": "Entity type cannot be changed."})

    def save(self, *args, **kwargs):
        self.full_clean()
        if kwargs.get("update_fields") and {
            "category",
            "category_definition",
            "category_definition_id",
        }.intersection(kwargs["update_fields"]):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                "category",
                "category_definition",
            }
        super().save(*args, **kwargs)


class PassportQuerySet(models.QuerySet):
    def publicly_visible(self, scope="identity"):
        grants = ConsentRecord.objects.filter(subject_id=OuterRef("entity_id"))
        identity = ConsentRecord.objects.active("identity").filter(subject_id=OuterRef("entity_id"))
        valid_consent = ConsentRecord.objects.active(scope).filter(subject_id=OuterRef("entity_id"))
        return (
            self.filter(status=Passport.Status.PUBLISHED, entity__publication_allowed=True)
            .alias(
                any_consent=Exists(grants),
                identity_consent=Exists(identity),
                scoped_consent=Exists(valid_consent),
            )
            .filter(
                (
                    ~Q(entity__kind__in=[Kind.ARTISAN, Kind.FARMER])
                    & Q(entity__consent_required=False)
                    & Q(any_consent=False)
                )
                | Q(identity_consent=True, scoped_consent=True)
            )
        )


class Passport(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        UNDER_REVIEW = "under_review", "Under review"
        PUBLISHED = "published", "Published"
        SUSPENDED = "suspended", "Suspended"
        WITHDRAWN = "withdrawn", "Withdrawn"

    entity = models.OneToOneField(Entity, on_delete=models.PROTECT, related_name="passport")
    public_id = models.CharField(max_length=45, unique=True, editable=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    issued_at = models.DateTimeField(null=True, blank=True, editable=False)
    responsible_administrator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="responsible_passports",
    )
    updated_at = models.DateTimeField(auto_now=True)
    objects = PassportQuerySet.as_manager()

    class Meta:
        permissions = [
            ("issue_passport", "Can issue passports"),
            ("withdraw_passport", "Can withdraw passports"),
            ("suspend_passport", "Can suspend passports"),
            ("review_passport", "Can review passports"),
            ("export_passport", "Can export published passport QR assets"),
        ]
        indexes = [models.Index(fields=["status", "updated_at"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=["draft", "under_review", "published", "suspended", "withdrawn"]
                ),
                name="passport_valid_status",
            )
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            old = Passport.objects.get(pk=self.pk)
            if old.public_id != self.public_id or old.entity_id != self.entity_id:
                raise ValidationError("Passport identity is immutable.")
            if old.status == self.Status.WITHDRAWN and self.status != self.Status.WITHDRAWN:
                raise ValidationError("Withdrawn passports cannot be republished.")
        elif not self.public_id:
            self.public_id = f"AA-{self.entity.kind}-{uuid.uuid4().hex.upper()}"
        if not re.fullmatch(r"AA-[A-Z0-9-]{1,42}", self.public_id):
            raise ValidationError({"public_id": "Invalid passport identifier."})
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Passports must be withdrawn, never deleted.")

    def __str__(self):
        return self.public_id


# Forward and reverse labels use one relationship, never duplicated inverse rows.
RELATIONS = {
    "produced_by": (
        {Kind.PRODUCT, Kind.PRODUCT_BATCH, Kind.MATERIAL_BATCH},
        {Kind.ARTISAN, Kind.FARMER, Kind.COLLECTIVE, Kind.BUSINESS, Kind.ORGANISATION},
        "Produced by",
        "Products produced",
    ),
    "contains": (
        {Kind.PRODUCT, Kind.PRODUCT_BATCH},
        {Kind.MATERIAL_BATCH},
        "Contains material batch",
        "Used in products",
    ),
    "batch_of": ({Kind.MATERIAL_BATCH}, {Kind.MATERIAL}, "Batch of", "Material batches"),
    "supplied_by": (
        {Kind.MATERIAL_BATCH},
        {Kind.SUPPLIER, Kind.FARMER, Kind.BUSINESS},
        "Supplied by",
        "Supplied batches",
    ),
    "located_in": (
        set(Kind.values),
        {Kind.VILLAGE, Kind.FARM, Kind.FACILITY, Kind.LOCATION},
        "Located in",
        "Associated entities",
    ),
    "derived_from": (
        {Kind.MATERIAL_BATCH, Kind.PRODUCT_BATCH},
        {Kind.MATERIAL_BATCH, Kind.PRODUCT_BATCH},
        "Derived from",
        "Downstream batches",
    ),
    "craft": (
        {Kind.PRODUCT, Kind.ARTISAN, Kind.COLLECTIVE},
        {Kind.CRAFT},
        "Associated craft",
        "Associated products and producers",
    ),
    "gi": (
        {Kind.PRODUCT, Kind.PRODUCT_BATCH, Kind.ARTISAN},
        {Kind.GI},
        "GI reference",
        "Associated entities",
    ),
    "heritage": (
        {Kind.PRODUCT, Kind.CRAFT, Kind.VILLAGE, Kind.ARTISAN, Kind.COLLECTIVE},
        {Kind.HERITAGE},
        "Cultural heritage",
        "Related entities",
    ),
    "member_of": (
        {Kind.FARMER, Kind.ARTISAN, Kind.SUPPLIER, Kind.BUSINESS},
        {Kind.COLLECTIVE, Kind.ORGANISATION},
        "Member of",
        "Members",
    ),
    "processed_at": (
        {Kind.MATERIAL_BATCH, Kind.PRODUCT_BATCH},
        {Kind.FACILITY},
        "Processed at",
        "Processed batches",
    ),
    "product_batch": (
        {Kind.PRODUCT_BATCH},
        {Kind.PRODUCT},
        "Batch of product",
        "Production batches",
    ),
}


class RelationshipQuerySet(models.QuerySet):
    def publicly_visible(self):
        visible_ids = Passport.objects.publicly_visible().values("entity_id")
        consented_ids = Passport.objects.publicly_visible("relationships").values("entity_id")
        return self.filter(
            published=True,
            source_id__in=visible_ids,
            target_id__in=visible_ids,
        ).filter(source_id__in=consented_ids, target_id__in=consented_ids)


class Relationship(models.Model):
    source = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="outgoing")
    target = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="incoming")
    kind = models.CharField(max_length=20, choices=[(k, v[2]) for k, v in RELATIONS.items()])
    role = models.CharField(max_length=120, blank=True)
    quantity = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    unit = models.CharField(max_length=30, blank=True)
    published = models.BooleanField(default=False)
    objects = RelationshipQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source", "target", "kind", "role"], name="unique_provenance_edge"
            ),
            models.CheckConstraint(condition=~Q(source=F("target")), name="no_self_edge"),
            models.CheckConstraint(
                condition=Q(quantity__isnull=True) | Q(quantity__gt=0), name="positive_quantity"
            ),
            models.CheckConstraint(
                condition=Q(quantity__isnull=True) | ~Q(unit=""), name="relationship_quantity_unit"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=list(RELATIONS)), name="relationship_valid_kind"
            ),
        ]
        indexes = [
            models.Index(fields=["source", "published"]),
            models.Index(fields=["target", "published"]),
        ]

    def clean(self):
        if self.source_id and self.target_id and self.kind in RELATIONS:
            a, b, _, _ = RELATIONS[self.kind]
            if (
                self.source.kind not in a
                or self.target.kind not in b
                or self.source_id == self.target_id
            ):
                raise ValidationError("Invalid source or target for this relationship type.")
        if self.quantity is not None and not self.unit.strip():
            raise ValidationError({"unit": "Specify the measurement unit."})
        if (
            self.source_id
            and self.target_id
            and self.kind in {"derived_from", "contains"}
            and self.source.kind in {Kind.MATERIAL_BATCH, Kind.PRODUCT_BATCH}
        ):
            _assert_acyclic([(self.source_id, self.target_id)], exclude_relationship=self.pk)

    def save(self, *args, **kwargs):
        # PostgreSQL row locking serialises ancestry mutations. Django's
        # SQLite implementation serialises writes but is development-only.
        with transaction.atomic():
            if self.kind in {"derived_from", "contains"}:
                _lock_ancestry()
            self.full_clean()
            super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.source} — {self.kind} — {self.target}"


class Claim(models.Model):
    class Status(models.TextChoices):
        UNVERIFIED = "unverified", "Unverified"
        SELF = "self_declared", "Self-declared"
        PENDING = "pending_review", "Pending review"
        EXPIRED = "expired", "Expired"
        REVIEWED = "reviewed", "Document reviewed"
        VERIFIED = "verified", "Independently verified"
        REJECTED = "rejected", "Rejected"

    entity = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="claims")
    text = models.CharField(max_length=500)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UNVERIFIED)
    public_summary = models.TextField(blank=True)
    published = models.BooleanField(default=False)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        permissions = [("review_claim", "Can review claims")]

    def clean(self):
        if self.status in (self.Status.REVIEWED, self.Status.VERIFIED) and (
            not self.reviewed_at or not self.public_summary.strip()
        ):
            raise ValidationError(
                "Reviewed claims require a review date and a public summary of the scope and method."
            )

    def __str__(self):
        return self.text


class AuditLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    passport = models.ForeignKey(Passport, on_delete=models.PROTECT, null=True, blank=True)
    entity = models.ForeignKey(Entity, on_delete=models.PROTECT, null=True, blank=True)
    action = models.CharField(max_length=30)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["action", "created_at"])]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Audit history is append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Audit history is append-only.")


class ValidatedModel(models.Model):
    """Application-level validation for ordinary model and admin writes."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class AttributeDefinition(ValidatedModel):
    class Type(models.TextChoices):
        TEXT = "text", "Text"
        INTEGER = "integer", "Integer"
        DECIMAL = "decimal", "Decimal"
        BOOLEAN = "boolean", "Boolean"
        DATE = "date", "Date"
        SELECTION = "selection", "Selection"
        MULTIPLE = "multiple", "Multiple selection"
        MEASUREMENT = "measurement", "Measurement with unit"
        REFERENCE = "reference", "Entity reference"

    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="definitions")
    key = models.SlugField(max_length=80)
    label = models.CharField(max_length=150)
    field_type = models.CharField(max_length=15, choices=Type.choices)
    required = models.BooleanField(default=False)
    public = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    options = models.JSONField(default=list, blank=True)
    rules = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["category", "key"], name="unique_category_attribute")
        ]
        ordering = ["category", "key"]

    def __str__(self):
        return f"{self.category}: {self.label}"

    def clean(self):
        if (
            not isinstance(self.options, list)
            or any(
                not isinstance(option, str) or not option.strip() or len(option) > 150
                for option in self.options
            )
            or len(self.options) != len(set(self.options))
        ):
            raise ValidationError({"options": "Enter unique, non-empty string options."})
        if (
            self.field_type in {self.Type.SELECTION, self.Type.MULTIPLE, self.Type.MEASUREMENT}
            and not self.options
        ):
            raise ValidationError({"options": "Define permitted choices or measurement units."})
        if not isinstance(self.rules, dict) or set(self.rules) - {
            "minimum",
            "maximum",
            "max_length",
            "target_kinds",
        }:
            raise ValidationError({"rules": "Unsupported validation rules."})
        if "max_length" in self.rules and (
            type(self.rules["max_length"]) is not int or not 1 <= self.rules["max_length"] <= 10000
        ):
            raise ValidationError({"rules": "max_length must be an integer from 1 to 10000."})
        lower = self.rules.get("minimum")
        upper = self.rules.get("maximum")
        if lower is not None:
            lower = _decimal(lower)
        if upper is not None:
            upper = _decimal(upper)
        if lower is not None and upper is not None and lower > upper:
            raise ValidationError({"rules": "minimum cannot exceed maximum."})
        if self.pk and AttributeValue.objects.filter(definition_id=self.pk).exists():
            previous = AttributeDefinition.objects.get(pk=self.pk)
            if any(
                getattr(previous, field) != getattr(self, field)
                for field in ("category_id", "key", "field_type", "options", "rules")
            ):
                raise ValidationError(
                    "Existing values use this definition; add a new definition for changed validation rules."
                )
        if "target_kinds" in self.rules:
            kinds = self.rules["target_kinds"]
            if not isinstance(kinds, list) or any(
                not isinstance(kind, str) or kind not in Kind.values for kind in kinds
            ):
                raise ValidationError({"rules": "target_kinds must contain valid entity types."})


def _decimal(value):
    # Money/quantity precision cannot safely pass through binary floats.
    if type(value) is bool or isinstance(value, float):
        raise ValidationError("Use an exact decimal string or integer.")
    try:
        converted = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Enter a valid decimal value.") from None
    if (
        not converted.is_finite()
        or len(converted.as_tuple().digits) > 18
        or abs(converted.as_tuple().exponent) > 18
    ):
        raise ValidationError("Decimal value exceeds supported precision.")
    return converted


class AttributeValueQuerySet(models.QuerySet):
    def publicly_visible(self):
        return (
            self.filter(
                public=True,
                definition__public=True,
                definition__active=True,
                entity_id__in=Passport.objects.publicly_visible().values("entity_id"),
            )
            .filter(
                entity_id__in=Passport.objects.publicly_visible("attributes").values("entity_id")
            )
            .filter(
                Q(reference__isnull=True)
                | Q(reference_id__in=Passport.objects.publicly_visible().values("entity_id"))
            )
        )


class AttributeValue(ValidatedModel):
    entity = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="typed_attributes")
    definition = models.ForeignKey(AttributeDefinition, on_delete=models.PROTECT)
    value = models.JSONField(null=True, blank=True)
    reference = models.ForeignKey(
        Entity, on_delete=models.PROTECT, null=True, blank=True, related_name="attribute_references"
    )
    public = models.BooleanField(default=False)
    objects = AttributeValueQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["entity", "definition"], name="unique_entity_attribute")
        ]

    def clean(self):
        if not self.entity_id or not self.definition_id:
            return
        d = self.definition
        value = self.value
        if self.entity.category_definition_id != d.category_id or not d.active:
            raise ValidationError(
                "Attribute definition must belong to the entity's active category."
            )
        if d.field_type != d.Type.REFERENCE and self.reference_id:
            raise ValidationError(
                {"reference": "Only reference fields can have an entity reference."}
            )
        number = None
        if d.field_type == d.Type.REFERENCE:
            if not self.reference_id or value is not None:
                raise ValidationError("Choose a reference entity; leave the JSON value empty.")
            if self.reference_id == self.entity_id:
                raise ValidationError("An attribute cannot reference its own entity.")
            if d.rules.get("target_kinds") and self.reference.kind not in d.rules["target_kinds"]:
                raise ValidationError("Reference entity has an invalid type.")
        elif d.field_type == d.Type.TEXT:
            if not isinstance(value, str) or len(value) > d.rules.get("max_length", 10000):
                raise ValidationError("Enter text within the allowed length.")
            if d.required and not value.strip():
                raise ValidationError("Required text cannot be empty.")
        elif d.field_type == d.Type.INTEGER:
            if type(value) is not int:
                raise ValidationError("Enter an integer.")
            number = _decimal(value)
        elif d.field_type == d.Type.DECIMAL:
            number = _decimal(value)
        elif d.field_type == d.Type.BOOLEAN:
            if type(value) is not bool:
                raise ValidationError("Enter true or false.")
        elif d.field_type == d.Type.DATE:
            try:
                if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            except ValueError:
                raise ValidationError("Enter a date in YYYY-MM-DD form.") from None
        elif d.field_type == d.Type.SELECTION:
            if not isinstance(value, str) or value not in d.options:
                raise ValidationError("Select an allowed option.")
        elif d.field_type == d.Type.MULTIPLE:
            if (
                not isinstance(value, list)
                or any(not isinstance(item, str) or item not in d.options for item in value)
                or len(value) != len(set(value))
                or (d.required and not value)
            ):
                raise ValidationError("Select unique allowed options.")
        elif d.field_type == d.Type.MEASUREMENT:
            if (
                not isinstance(value, dict)
                or set(value) != {"amount", "unit"}
                or value["unit"] not in d.options
            ):
                raise ValidationError("Provide amount and an allowed unit.")
            number = _decimal(value["amount"])
        if number is not None:
            if "minimum" in d.rules and number < _decimal(d.rules["minimum"]):
                raise ValidationError("Value is below the permitted minimum.")
            if "maximum" in d.rules and number > _decimal(d.rules["maximum"]):
                raise ValidationError("Value exceeds the permitted maximum.")
        if self.public and not d.public:
            raise ValidationError({"public": "This attribute definition is not public."})


def validate_required_attributes(entity):
    if not entity.category_definition_id:
        return
    missing = entity.category_definition.definitions.filter(active=True, required=True).exclude(
        pk__in=entity.typed_attributes.values("definition_id")
    )
    labels = list(missing.values_list("label", flat=True))
    if labels:
        raise ValidationError("Required attributes missing: " + ", ".join(labels))


class TypedEntityRecord(ValidatedModel):
    entity = models.OneToOneField(Entity, primary_key=True, on_delete=models.PROTECT)
    allowed_kinds = ()

    class Meta:
        abstract = True

    def clean(self):
        if self.entity_id and self.entity.kind not in self.allowed_kinds:
            raise ValidationError({"entity": "Entity type does not match this record."})

    def __str__(self):
        return str(self.entity)


class Product(TypedEntityRecord):
    allowed_kinds = (Kind.PRODUCT,)
    internal_reference = models.CharField(max_length=120, blank=True)


class BatchRecord(TypedEntityRecord):
    batch_number = models.CharField(max_length=120)
    batch_namespace = models.CharField(
        max_length=120, blank=True, help_text="Identifier issuer or organisation."
    )
    quantity = models.DecimalField(max_digits=18, decimal_places=6)
    unit = models.CharField(max_length=30)

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="%(class)s_positive_quantity"),
            models.UniqueConstraint(
                fields=["batch_namespace", "batch_number"],
                condition=~Q(batch_namespace=""),
                name="%(class)s_unique_scoped_batch",
            ),
        ]

    def clean(self):
        super().clean()
        if not self.unit.strip():
            raise ValidationError({"unit": "Specify a unit."})
        if not self.batch_number.strip():
            raise ValidationError({"batch_number": "Specify a batch number."})

    def save(self, *args, **kwargs):
        if self.entity_id:
            with transaction.atomic():
                _lock_ancestry()
                self.full_clean()
                existing = EventInput.objects.filter(batch_id=self.entity_id)
                if existing.exclude(unit=self.unit).exists():
                    raise ValidationError({"unit": "Cannot change the unit of a consumed batch."})
                total = existing.aggregate(total=Sum("quantity"))["total"] or Decimal("0")
                if self.quantity is not None and self.quantity < total:
                    raise ValidationError(
                        {"quantity": "Quantity is less than the consumed batch amount."}
                    )
                output = EventOutput.objects.filter(batch_id=self.entity_id).first()
                if output and (self.unit != output.unit or self.quantity != output.quantity):
                    raise ValidationError(
                        "Batch quantities and units must match its originating event output."
                    )
                super().save(*args, **kwargs)
        else:
            super().save(*args, **kwargs)


class ProductBatch(BatchRecord):
    allowed_kinds = (Kind.PRODUCT_BATCH,)
    manufactured_on = models.DateField(null=True, blank=True)
    best_before = models.DateField(null=True, blank=True)

    def clean(self):
        super().clean()
        if self.manufactured_on and self.best_before and self.best_before < self.manufactured_on:
            raise ValidationError({"best_before": "Cannot precede the manufacturing date."})


class ProducerProfile(TypedEntityRecord):
    allowed_kinds = (Kind.ARTISAN, Kind.FARMER)
    practice = models.CharField(max_length=150, blank=True)


class Material(TypedEntityRecord):
    allowed_kinds = (Kind.MATERIAL,)
    specification = models.TextField(blank=True)


class TraceabilityBasis(models.TextChoices):
    UNKNOWN = "unknown", "Unknown"
    DIRECT = "direct", "Recorded batch identity"
    MASS_BALANCE = "mass_balance", "Mass balance"
    ESTIMATED = "estimated", "Estimated sourcing"


class MaterialBatch(BatchRecord):
    allowed_kinds = (Kind.MATERIAL_BATCH,)
    harvested_on = models.DateField(null=True, blank=True)
    traceability_basis = models.CharField(
        max_length=15, choices=TraceabilityBasis.choices, default=TraceabilityBasis.UNKNOWN
    )


class SupplierProfile(TypedEntityRecord):
    allowed_kinds = (Kind.SUPPLIER,)
    registration_reference = models.CharField(max_length=150, blank=True)


class Location(TypedEntityRecord):
    allowed_kinds = (Kind.LOCATION, Kind.VILLAGE, Kind.FARM, Kind.FACILITY)
    country = models.CharField(max_length=100, blank=True)
    administrative_region = models.CharField(max_length=150, blank=True)
    district = models.CharField(max_length=150, blank=True)


class Craft(TypedEntityRecord):
    allowed_kinds = (Kind.CRAFT, Kind.HERITAGE)
    tradition = models.TextField(blank=True)


class GIRegistration(TypedEntityRecord):
    allowed_kinds = (Kind.GI,)
    jurisdiction = models.CharField(max_length=100)
    registration_number = models.CharField(max_length=150)
    registration_date = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["jurisdiction", "registration_number"], name="unique_gi_registration"
            )
        ]


class Organisation(TypedEntityRecord):
    allowed_kinds = (Kind.ORGANISATION, Kind.BUSINESS, Kind.COLLECTIVE)
    registration_reference = models.CharField(max_length=150, blank=True)


class AncestryLock(models.Model):
    """One row serialises topology/quantity writes in a transactional database."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)


def _lock_ancestry():
    AncestryLock.objects.get_or_create(pk=1)
    return AncestryLock.objects.select_for_update().get(pk=1)


def _assert_acyclic(
    new_edges, *, exclude_relationship=None, exclude_input=None, exclude_output=None
):
    """Check direct edges plus event-derived ancestry using downstream -> upstream orientation."""
    edges = defaultdict(set)
    direct = Relationship.objects.filter(
        Q(kind="derived_from") | Q(kind="contains", source__kind=Kind.PRODUCT_BATCH)
    )
    if exclude_relationship is not None:
        direct = direct.exclude(pk=exclude_relationship)
    for child, ancestor in direct.values_list("source_id", "target_id"):
        edges[child].add(ancestor)
    inputs = EventInput.objects.all()
    outputs = EventOutput.objects.all()
    if exclude_input is not None:
        inputs = inputs.exclude(pk=exclude_input)
    if exclude_output is not None:
        outputs = outputs.exclude(pk=exclude_output)
    by_event = defaultdict(set)
    for event, batch in inputs.values_list("event_id", "batch_id"):
        by_event[event].add(batch)
    for event, batch in outputs.values_list("event_id", "batch_id"):
        edges[batch].update(by_event[event])

    def reaches(start, goal):
        queue = [start]
        seen = set()
        while queue:
            node = queue.pop()
            if node == goal:
                return True
            if node not in seen:
                seen.add(node)
                queue.extend(edges[node] - seen)
        return False

    for child, ancestor in new_edges:
        if reaches(ancestor, child):
            raise ValidationError("Material ancestry cannot contain a cycle or self-reference.")
        edges[child].add(ancestor)


def _batch_details(entity):
    if entity.kind == Kind.MATERIAL_BATCH:
        return MaterialBatch.objects.filter(entity=entity).first()
    if entity.kind == Kind.PRODUCT_BATCH:
        return ProductBatch.objects.filter(entity=entity).first()
    return None


class ProvenanceEvent(ValidatedModel):
    class Type(models.TextChoices):
        HARVEST = "harvest", "Harvest"
        TRANSFORM = "transform", "Transformation"
        SPLIT = "split", "Split"
        MERGE = "merge", "Merge"
        PACK = "pack", "Packaging"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        RECORDED = "recorded", "Recorded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    idempotency_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    external_reference = models.CharField(max_length=150, blank=True)
    event_type = models.CharField(max_length=12, choices=Type.choices)
    status = models.CharField(max_length=12, default=Status.DRAFT, choices=Status.choices)
    published = models.BooleanField(default=False)
    occurred_at = models.DateTimeField(default=timezone.now)
    facility = models.ForeignKey(
        Entity, on_delete=models.PROTECT, null=True, blank=True, related_name="facility_events"
    )
    basis = models.CharField(
        max_length=15, choices=TraceabilityBasis.choices, default=TraceabilityBasis.UNKNOWN
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    notes = models.TextField(blank=True, help_text="Internal notes. Not public provenance claims.")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(published=False) | Q(status="recorded"),
                name="only_recorded_event_public",
            ),
            models.UniqueConstraint(
                fields=["external_reference"],
                condition=~Q(external_reference=""),
                name="unique_event_external_reference",
            ),
        ]
        indexes = [models.Index(fields=["event_type", "occurred_at"])]

    def clean(self):
        if self.published and self.status != self.Status.RECORDED:
            raise ValidationError("Only recorded events may be published.")
        if self.facility_id and self.facility.kind not in {Kind.FACILITY, Kind.FARM, Kind.LOCATION}:
            raise ValidationError({"facility": "Use a processing facility, farm or location."})
        if self.status == self.Status.RECORDED:
            if self._state.adding:
                raise ValidationError(
                    "Create a draft event and record its batches before finalising it."
                )
            if not self.recorded_by_id:
                raise ValidationError({"recorded_by": "Record the responsible administrator."})
            inputs, outputs = list(self.inputs.all()), list(self.outputs.all())
            if not outputs or (self.event_type != self.Type.HARVEST and not inputs):
                raise ValidationError(
                    "Recorded events require output and, except harvest, input batches."
                )
            if self.event_type == self.Type.HARVEST and inputs:
                raise ValidationError("A harvest event cannot consume input batches.")
            if self.event_type == self.Type.SPLIT and (len(inputs) != 1 or len(outputs) < 2):
                raise ValidationError("Splits require one input and at least two outputs.")
            if self.event_type == self.Type.MERGE and (len(inputs) < 2 or len(outputs) != 1):
                raise ValidationError("Merges require at least two inputs and one output.")
            if self.event_type in {self.Type.SPLIT, self.Type.MERGE}:
                if len({entry.unit for entry in inputs + outputs}) != 1:
                    raise ValidationError("Splits and merges must use the same units.")
                if sum(entry.quantity for entry in inputs) != sum(
                    entry.quantity for entry in outputs
                ):
                    raise ValidationError(
                        "Splits and merges must balance; use a transformation to record loss."
                    )
        if not self._state.adding:
            old = ProvenanceEvent.objects.get(pk=self.pk)
            if old.idempotency_key != self.idempotency_key:
                raise ValidationError("Event identity is immutable.")
            if old.status == self.Status.RECORDED:
                changes = [
                    field.attname
                    for field in self._meta.concrete_fields
                    if field.attname != "published"
                    and getattr(self, field.attname) != getattr(old, field.attname)
                ]
                if changes:
                    raise ValidationError("Recorded provenance events are immutable.")

    def save(self, *args, **kwargs):
        with transaction.atomic():
            _lock_ancestry()
            super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status == self.Status.RECORDED:
            raise ValidationError("Recorded provenance events cannot be deleted.")
        return super().delete(*args, **kwargs)


class EventParticipation(ValidatedModel):
    batch = models.ForeignKey(Entity, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=6)
    unit = models.CharField(max_length=30)

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="%(class)s_positive_quantity"),
            models.UniqueConstraint(fields=["event", "batch"], name="%(class)s_unique_event_batch"),
        ]

    def clean(self):
        if not self.event_id or not self.batch_id:
            return
        if ProvenanceEvent.objects.get(pk=self.event_id).status == ProvenanceEvent.Status.RECORDED:
            raise ValidationError("Recorded events cannot be modified.")
        if self.pk:
            previous = type(self).objects.get(pk=self.pk)
            if previous.event.status == ProvenanceEvent.Status.RECORDED:
                raise ValidationError("Recorded events cannot be modified.")
        batch = _batch_details(self.batch)
        if not batch:
            raise ValidationError(
                {"batch": "Create a specialised material or product batch first."}
            )
        if self.unit != batch.unit:
            raise ValidationError({"unit": "Use the recorded batch unit."})
        if self.quantity is None or self.quantity <= 0:
            raise ValidationError({"quantity": "Batch quantities must be positive."})

    def save(self, *args, **kwargs):
        with transaction.atomic():
            _lock_ancestry()
            super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            _lock_ancestry()
            if (
                ProvenanceEvent.objects.get(pk=self.event_id).status
                == ProvenanceEvent.Status.RECORDED
            ):
                raise ValidationError("Recorded events cannot be modified.")
            return super().delete(*args, **kwargs)


class EventInput(EventParticipation):
    event = models.ForeignKey(ProvenanceEvent, on_delete=models.PROTECT, related_name="inputs")

    def clean(self):
        super().clean()
        if not self.event_id or not self.batch_id or self.quantity is None:
            return
        batch = _batch_details(self.batch)
        allocated = EventInput.objects.filter(batch_id=self.batch_id).exclude(pk=self.pk)
        total = allocated.aggregate(total=Sum("quantity"))["total"] or Decimal("0")
        if total + self.quantity > batch.quantity:
            raise ValidationError({"quantity": "Input exceeds the remaining recorded quantity."})
        _assert_acyclic(
            [
                (output, self.batch_id)
                for output in self.event.outputs.values_list("batch_id", flat=True)
            ],
            exclude_input=self.pk,
        )


class EventOutput(EventParticipation):
    event = models.ForeignKey(ProvenanceEvent, on_delete=models.PROTECT, related_name="outputs")
    batch = models.OneToOneField(
        Entity, on_delete=models.PROTECT, related_name="origin_event_output"
    )

    class Meta(EventParticipation.Meta):
        abstract = False

    def clean(self):
        super().clean()
        if not self.event_id or not self.batch_id or self.quantity is None:
            return
        batch = _batch_details(self.batch)
        if self.quantity != batch.quantity:
            raise ValidationError({"quantity": "Output must match the recorded batch quantity."})
        _assert_acyclic(
            [
                (self.batch_id, source)
                for source in self.event.inputs.values_list("batch_id", flat=True)
            ],
            exclude_output=self.pk,
        )


def batch_ancestry(entity, reverse=False, recorded_only=True, public_only=False):
    """Get direct neighbours without creating redundant relationship rows."""
    direction = "source_id" if reverse else "target_id"
    filter_col = "target_id" if reverse else "source_id"
    relations = (
        Relationship.objects.publicly_visible() if public_only else Relationship.objects.all()
    )
    direct = relations.filter(
        Q(kind="derived_from") | Q(kind="contains", source__kind=Kind.PRODUCT_BATCH),
        **{filter_col: entity.pk},
    )
    if public_only:
        recorded_only = True
        if (
            not Passport.objects.publicly_visible("relationships")
            .filter(entity_id=entity.pk)
            .exists()
        ):
            return Entity.objects.none()
    found = set(direct.values_list(direction, flat=True))
    if reverse:
        participations = EventInput.objects.filter(batch_id=entity.pk)
        if recorded_only:
            participations = participations.filter(event__status=ProvenanceEvent.Status.RECORDED)
        if public_only:
            participations = participations.filter(event__published=True)
        found.update(
            EventOutput.objects.filter(event_id__in=participations.values("event_id")).values_list(
                "batch_id", flat=True
            )
        )
    else:
        participations = EventOutput.objects.filter(batch_id=entity.pk)
        if recorded_only:
            participations = participations.filter(event__status=ProvenanceEvent.Status.RECORDED)
        if public_only:
            participations = participations.filter(event__published=True)
        found.update(
            EventInput.objects.filter(event_id__in=participations.values("event_id")).values_list(
                "batch_id", flat=True
            )
        )
    result = Entity.objects.filter(pk__in=found)
    if public_only:
        result = result.filter(
            pk__in=Passport.objects.publicly_visible("relationships").values("entity_id")
        )
    return result


class EvidenceDocument(ValidatedModel):
    entity = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="evidence")
    storage_key = models.CharField(max_length=300, unique=True)
    display_name = models.CharField(max_length=200)
    content_type = models.CharField(max_length=100)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="uploaded_evidence"
    )
    approved_public = models.BooleanField(default=False)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="approved_evidence",
        null=True,
        blank=True,
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        permissions = [("view_private_evidence", "Can view private evidence")]
        constraints = [
            models.CheckConstraint(condition=Q(size_bytes__gt=0), name="evidence_positive_size")
        ]

    def clean(self):
        if not re.fullmatch(r"[A-Za-z0-9._/-]+", self.storage_key) or any(
            part in {"", ".", ".."} for part in self.storage_key.split("/")
        ):
            raise ValidationError({"storage_key": "Use a safe relative object key."})
        if self.size_bytes is not None and not 0 < self.size_bytes <= 20 * 1024 * 1024:
            raise ValidationError({"size_bytes": "Evidence must be between 1 byte and 20 MiB."})
        if self.content_type not in {
            "application/pdf",
            "image/jpeg",
            "image/png",
            "image/webp",
            "text/plain",
            "text/csv",
        }:
            raise ValidationError({"content_type": "Unsupported evidence content type."})
        if self.sha256 and not re.fullmatch("[0-9a-fA-F]{64}", self.sha256):
            raise ValidationError({"sha256": "Enter a valid hexadecimal SHA-256 digest."})
        if self.approved_public and not (self.approved_by_id and self.approved_at):
            raise ValidationError("Public evidence requires explicit approval and a review date.")


class VerificationRecord(ValidatedModel):
    claim = models.ForeignKey(Claim, on_delete=models.PROTECT, related_name="reviews")
    evidence = models.ForeignKey(EvidenceDocument, on_delete=models.PROTECT, null=True, blank=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    method = models.CharField(max_length=150)
    outcome = models.CharField(max_length=20, choices=Claim.Status.choices)
    scope = models.TextField()
    limitations = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(default=timezone.now)
    valid_until = models.DateTimeField(null=True, blank=True)

    def clean(self):
        if not self._state.adding:
            raise ValidationError("Preserve verification history by recording a new review.")
        if self.valid_until and self.valid_until < self.reviewed_at:
            raise ValidationError({"valid_until": "Cannot precede the review date."})
        if self.outcome in {Claim.Status.REVIEWED, Claim.Status.VERIFIED} and not self.evidence_id:
            raise ValidationError({"evidence": "A reviewed claim requires supporting evidence."})
        if self.evidence_id and self.claim_id and self.evidence.entity_id != self.claim.entity_id:
            raise ValidationError({"evidence": "Evidence must concern the claim's entity."})

    def delete(self, *args, **kwargs):
        raise ValidationError("Verification records cannot be deleted.")


class ConsentQuerySet(models.QuerySet):
    def active(self, scope="identity", at=None):
        at = at or timezone.now()
        return (
            self.filter(scope=scope, valid_from__lte=at, obtained_at__lte=at)
            .filter(Q(valid_until__isnull=True) | Q(valid_until__gt=at))
            .filter(Q(withdrawn_at__isnull=True) | Q(withdrawn_at__gt=at))
        )


class ConsentRecord(ValidatedModel):
    class Scope(models.TextChoices):
        IDENTITY = "identity", "Name and identity"
        DESCRIPTION = "description", "Public description"
        ATTRIBUTES = "attributes", "Category attributes"
        RELATIONSHIPS = "relationships", "Related public records"
        IMAGES = "images", "Photographs"

    subject = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="consent_records")
    grantor_name = models.CharField(
        max_length=200, help_text="Private name of consenting person or organisation."
    )
    purpose = models.CharField(max_length=200)
    scope = models.CharField(max_length=20, choices=Scope.choices)
    obtained_at = models.DateTimeField(default=timezone.now)
    valid_from = models.DateTimeField(default=timezone.now)
    valid_until = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    evidence = models.ForeignKey(EvidenceDocument, on_delete=models.PROTECT, null=True, blank=True)
    evidence_reference = models.CharField(max_length=250, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    objects = ConsentQuerySet.as_manager()

    class Meta:
        permissions = [("manage_consent", "Can record and withdraw consent")]
        indexes = [models.Index(fields=["subject", "scope", "withdrawn_at"])]

    def clean(self):
        if not self.purpose.strip() or not self.grantor_name.strip():
            raise ValidationError("Document the grantor and publication purpose.")
        if not self.evidence_id and not self.evidence_reference.strip():
            raise ValidationError(
                "Record an evidence reference or link to supporting documentation."
            )
        if self.evidence_id and self.subject_id and self.evidence.entity_id != self.subject_id:
            raise ValidationError({"evidence": "Evidence must relate to the consent subject."})
        if self.valid_until and self.valid_until <= self.valid_from:
            raise ValidationError({"valid_until": "Must follow the start of consent."})
        if self.withdrawn_at and self.withdrawn_at < self.obtained_at:
            raise ValidationError({"withdrawn_at": "Withdrawal cannot precede obtaining consent."})
        if self.pk:
            previous = ConsentRecord.objects.get(pk=self.pk)
            immutable = [
                "subject_id",
                "grantor_name",
                "purpose",
                "scope",
                "obtained_at",
                "valid_from",
                "valid_until",
                "evidence_id",
                "evidence_reference",
                "recorded_by_id",
            ]
            if any(getattr(self, field) != getattr(previous, field) for field in immutable):
                raise ValidationError(
                    "Preserve consent history: withdraw this grant and record a new one."
                )
            if previous.withdrawn_at and self.withdrawn_at != previous.withdrawn_at:
                raise ValidationError("A withdrawn consent record cannot be reactivated.")

    def delete(self, *args, **kwargs):
        raise ValidationError("Withdraw consent instead of deleting the record.")


class PassportVersion(ValidatedModel):
    passport = models.ForeignKey(Passport, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    snapshot = models.JSONField(default=dict)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=250, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["passport", "version"], name="unique_passport_version"),
            models.CheckConstraint(condition=Q(version__gt=0), name="positive_passport_version"),
        ]

    def clean(self):
        if not isinstance(self.snapshot, dict):
            raise ValidationError({"snapshot": "Record a structured content snapshot."})
        if not self._state.adding:
            raise ValidationError("Passport versions are immutable.")

    def delete(self, *args, **kwargs):
        raise ValidationError("Passport versions cannot be deleted.")


class PassportIssuance(ValidatedModel):
    passport = models.OneToOneField(Passport, on_delete=models.PROTECT, related_name="issuance")
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    issued_at = models.DateTimeField(default=timezone.now)
    idempotency_key = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)

    def clean(self):
        if not self._state.adding:
            raise ValidationError("Issuance records are immutable.")

    def delete(self, *args, **kwargs):
        raise ValidationError("Issuance records cannot be deleted.")


class AssistantDraftAccess(models.Model):
    """Revocable public-key access to draft-only machine operations."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    label = models.CharField(max_length=100)
    public_key = models.CharField(
        max_length=64,
        unique=True,
        help_text="Ed25519 public key: 64 lowercase hexadecimal characters. Never enter a private key.",
    )
    enabled = models.BooleanField(
        default=False, help_text="Allow this key to create and update only its own private drafts."
    )
    actor = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assistant_draft_access",
        editable=False,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Assistant draft access"

    def clean(self):
        if not re.fullmatch(r"[0-9a-f]{64}", self.public_key or ""):
            raise ValidationError({"public_key": "Enter a 32-byte lowercase hexadecimal public key."})
        old = AssistantDraftAccess.objects.filter(pk=self.pk).first()
        if old and (old.public_key != self.public_key or old.actor_id != self.actor_id):
            raise ValidationError("Rotate access by creating a new credential and disabling this one.")

    def __str__(self):
        return self.label


class AssistantOwnedDraft(models.Model):
    """The immutable association between one machine credential and its draft."""

    credential = models.ForeignKey(AssistantDraftAccess, on_delete=models.PROTECT)
    entity = models.OneToOneField(Entity, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class AssistantDraftOperation(models.Model):
    """Only hashes and result references, never raw payloads or signatures."""

    credential = models.ForeignKey(AssistantDraftAccess, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    body_hash = models.CharField(max_length=64)
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["credential", "request_id"], name="unique_assistant_draft_request"
            ),
        ]
        indexes = [models.Index(fields=["credential", "created_at"])]


class PublicEnquiry(models.Model):
    """Private first-party enquiry received from the public contact channel."""

    class Purpose(models.TextChoices):
        GENERAL = "general", "General"
        VISITOR = "experience-visitor", "Experience visitor"
        HOST = "experience-host", "Experience host"
        SALES = "sales", "Sales"
        ENTERPRISE = "enterprise", "Enterprise quotation"
        ARTISAN = "artisan", "Artisan onboarding"
        FARMER = "farmer", "Farmer onboarding"
        PARTNERSHIP = "partnership", "Partnership"
        CORRECTION = "correction", "Provenance correction"
        CONSENT = "consent-withdrawal", "Consent withdrawal"

    class Status(models.TextChoices):
        NEW = "new", "New"
        IN_PROGRESS = "in-progress", "In progress"
        WAITING = "waiting", "Waiting for reply"
        CLOSED = "closed", "Closed"

    ACTIVE_STATUSES = (Status.NEW, Status.IN_PROGRESS, Status.WAITING)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    purpose = models.CharField(max_length=32, choices=Purpose.choices)
    name = models.CharField(max_length=100)
    email = models.EmailField(max_length=254)
    message = models.TextField(max_length=2000)
    craft_region = models.CharField(max_length=180, blank=True)
    preferred_date = models.CharField(max_length=100, blank=True)
    party_size = models.PositiveSmallIntegerField(null=True, blank=True)
    acknowledged_privacy = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.NEW, db_default=Status.NEW, db_index=True
    )
    follow_up_on = models.DateField(
        null=True, blank=True, db_index=True,
        help_text="Date for the next follow-up. Leave blank if none is needed.",
    )
    internal_note = models.TextField(
        max_length=1000, blank=True, default="", db_default="",
        help_text="Private operational note. Do not enter credentials or sensitive documents.",
    )

    def __str__(self):
        return f"Enquiry {self.pk}"


class PublicEnquiryRateBucket(models.Model):
    """Serialize the global daily intake cap; contains no PII."""

    day = models.DateField(primary_key=True)
    count = models.PositiveIntegerField(default=0)
