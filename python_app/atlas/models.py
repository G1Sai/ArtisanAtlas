import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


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


class Category(models.TextChoices):
    TEXTILES = "textiles", "Textiles and apparel"
    WOOD = "woodcraft", "Woodcraft and furniture"
    FOOD = "food", "Food and beverages"
    POTTERY = "pottery", "Pottery and ceramics"
    METAL = "metalcraft", "Metalcraft and jewellery"
    AGRICULTURE = "agriculture", "Agriculture"
    NATURAL = "natural", "Natural products"
    OTHER = "other", "Other"


class Entity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=3, choices=Kind.choices)
    name = models.CharField(max_length=200)
    description = models.TextField(
        blank=True, help_text="Public description only. Do not enter private evidence."
    )
    category = models.CharField(max_length=20, choices=Category.choices, blank=True)
    attributes = models.JSONField(
        default=dict,
        blank=True,
        help_text="Public category attributes only; values must be strings.",
    )
    consent = models.BooleanField(
        default=False, help_text="Documented permission to publish identifiable person information."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    def clean(self):
        if not isinstance(self.attributes, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in self.attributes.items()
        ):
            raise ValidationError(
                {"attributes": "Use a JSON object containing string values only."}
            )
        if self.kind in (Kind.PRODUCT, Kind.PRODUCT_BATCH) and not self.category:
            raise ValidationError({"category": "Choose a product category."})
        if self.pk and Entity.objects.filter(pk=self.pk).exclude(kind=self.kind).exists():
            raise ValidationError({"kind": "Entity type cannot be changed."})


class Passport(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        WITHDRAWN = "withdrawn", "Withdrawn"

    entity = models.OneToOneField(Entity, on_delete=models.PROTECT, related_name="passport")
    public_id = models.CharField(max_length=45, unique=True, editable=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    issued_at = models.DateTimeField(null=True, blank=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if self.pk:
            old = Passport.objects.get(pk=self.pk)
            if old.public_id != self.public_id or old.entity_id != self.entity_id:
                raise ValidationError("Passport identity is immutable.")
        elif not self.public_id:
            self.public_id = f"AA-{self.entity.kind}-{uuid.uuid4().hex.upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.public_id


# Forward and reverse labels use one relationship, never duplicated inverse rows.
RELATIONS = {
    "produced_by": (
        {Kind.PRODUCT, Kind.PRODUCT_BATCH},
        {Kind.ARTISAN, Kind.FARMER, Kind.COLLECTIVE, Kind.BUSINESS},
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
        {Kind.VILLAGE, Kind.FARM, Kind.FACILITY},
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
    "product_batch": (
        {Kind.PRODUCT_BATCH},
        {Kind.PRODUCT},
        "Batch of product",
        "Production batches",
    ),
}


class Relationship(models.Model):
    source = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="outgoing")
    target = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="incoming")
    kind = models.CharField(max_length=20, choices=[(k, v[2]) for k, v in RELATIONS.items()])
    role = models.CharField(max_length=120, blank=True)
    quantity = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    unit = models.CharField(max_length=30, blank=True)
    published = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source", "target", "kind", "role"], name="unique_provenance_edge"
            ),
            models.CheckConstraint(condition=~Q(source=F("target")), name="no_self_edge"),
            models.CheckConstraint(
                condition=Q(quantity__isnull=True) | Q(quantity__gt=0), name="positive_quantity"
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
        if self.quantity is not None and not self.unit:
            raise ValidationError({"unit": "Specify the measurement unit."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.source} — {self.kind} — {self.target}"


class Claim(models.Model):
    class Status(models.TextChoices):
        UNVERIFIED = "unverified", "Unverified"
        SELF = "self_declared", "Self-declared"
        REVIEWED = "reviewed", "Document reviewed"
        VERIFIED = "verified", "Independently verified"
        REJECTED = "rejected", "Rejected"

    entity = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="claims")
    text = models.CharField(max_length=500)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UNVERIFIED)
    public_summary = models.TextField(blank=True)
    published = models.BooleanField(default=False)
    reviewed_at = models.DateTimeField(null=True, blank=True)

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
    passport = models.ForeignKey(Passport, on_delete=models.PROTECT)
    action = models.CharField(max_length=30)
    created_at = models.DateTimeField(auto_now_add=True)
