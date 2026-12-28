"""Institutional prospect data, intentionally separate from public passports."""

import re
import unicodedata
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def normalize_registration(value):
    return "".join(ch for ch in normalize(value) if ch.isalnum())


def duplicate_prospect(name_key, location_key, registration_key=""):
    query = Q(name_key=name_key, location_key=location_key)
    if registration_key:
        query |= Q(registration_key=registration_key)
    return Prospect.objects.filter(query)


def safe_public_url(value):
    if value:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValidationError("Enter a public HTTP(S) source without credentials.")


class Validated(models.Model):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class Prospect(Validated):
    class Status(models.TextChoices):
        RESEARCH = "research", "Research pending"
        VERIFIED = "verified", "Verified"
        READY = "ready", "Ready for founder review"
        CONTACTED = "contacted", "Contacted"
        REPLIED = "replied", "Replied"
        MEETING = "meeting", "Meeting"
        PILOT = "pilot", "Pilot discussion"
        PARTNER = "partner", "Partner"
        CLOSED = "closed", "Closed"
        SUPPRESSED = "suppressed", "Do not contact"

    institution_name = models.CharField(max_length=250)
    institution_type = models.CharField(max_length=120)
    name_key = models.CharField(max_length=300, editable=False)
    location_key = models.CharField(max_length=300, editable=False)
    country = models.CharField(max_length=100, default="India")
    state = models.CharField(max_length=120)
    district = models.CharField(max_length=120, blank=True)
    city_or_village = models.CharField(max_length=120, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    cluster = models.CharField(max_length=200, blank=True)
    registration_identifier = models.CharField(max_length=200, blank=True)
    registration_key = models.CharField(max_length=200, blank=True, editable=False)
    registration_source = models.URLField(max_length=700, validators=[safe_public_url], blank=True)
    data_as_of = models.DateField(
        null=True,
        blank=True,
        help_text="Source observation date; leave empty if unknown, not the date you reviewed it.",
    )
    categories = models.CharField(max_length=500, blank=True)
    gi_product = models.CharField(max_length=250, blank=True)
    gi_reference = models.CharField(max_length=200, blank=True)
    institution_source = models.URLField(max_length=700, validators=[safe_public_url])
    gi_source = models.URLField(max_length=700, validators=[safe_public_url], blank=True)
    producer_estimate = models.PositiveIntegerField(null=True, blank=True)
    passport_estimate = models.PositiveIntegerField(null=True, blank=True)
    estimate_basis = models.TextField(blank=True)
    estimate_source = models.URLField(max_length=700, validators=[safe_public_url], blank=True)
    website = models.URLField(max_length=700, validators=[safe_public_url], blank=True)
    public_email = models.EmailField(max_length=254, blank=True)
    public_phone = models.CharField(max_length=40, blank=True)
    decision_maker_name = models.CharField(max_length=150, blank=True)
    decision_maker_title = models.CharField(max_length=150, blank=True)
    contact_source = models.URLField(max_length=700, validators=[safe_public_url], blank=True)
    decision_maker_source = models.URLField(
        max_length=700, validators=[safe_public_url], blank=True
    )
    contact_qualification_notes = models.TextField(
        blank=True,
        help_text="Why the public organisational route is appropriate; document limitations.",
    )
    alternative_contact_routes = models.TextField(
        blank=True,
        help_text="Other official offices/routes for this same institution, with public source and verification date. Do not duplicate the prospect.",
    )
    verified_on = models.DateField(null=True, blank=True)
    score = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])
    score_basis = models.TextField(blank=True)
    next_action = models.CharField(max_length=300, blank=True)
    next_action_on = models.DateField(null=True, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="crm_prospects",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RESEARCH)
    notes = models.TextField(
        blank=True,
        help_text="Institutional context only; no confidential personal details or passwords.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["name_key", "location_key"], name="crm_unique_institution_location"
            ),
            models.UniqueConstraint(
                fields=["registration_key"],
                condition=~Q(registration_key=""),
                name="crm_unique_registration_nonblank",
            ),
            models.CheckConstraint(condition=Q(score__lte=100), name="crm_score_max"),
        ]
        indexes = [
            models.Index(fields=["state", "status"]),
            models.Index(fields=["status", "next_action_on"]),
        ]
        permissions = [
            ("import_prospect", "Can import institutional prospects"),
            ("export_prospect", "Can export private prospect CSV"),
            ("manage_suppression", "Can record institutional suppression"),
        ]

    def __str__(self):
        return self.institution_name

    def clean(self):
        self.name_key = normalize(self.institution_name)
        self.registration_key = normalize_registration(self.registration_identifier)
        if self.registration_identifier and (
            not self.registration_key or not self.registration_source
        ):
            raise ValidationError(
                {
                    "registration_identifier": "A registration identifier requires an official source."
                }
            )
        if self.data_as_of and self.data_as_of > timezone.localdate():
            raise ValidationError({"data_as_of": "Source date cannot be in the future."})
        if self.data_as_of and self.verified_on and self.data_as_of > self.verified_on:
            raise ValidationError(
                {"data_as_of": "Source date cannot follow the date it was verified."}
            )
        if self.alternative_contact_routes and not (self.contact_source and self.verified_on):
            raise ValidationError(
                {
                    "alternative_contact_routes": "Document public contact source and verification date."
                }
            )
        self.location_key = "|".join(
            map(normalize, (self.country, self.state, self.district, self.city_or_village))
        )
        if not self.name_key or not normalize(self.state):
            raise ValidationError("Institution name and state are required.")
        if len(self.name_key) > 300 or len(self.location_key) > 300:
            raise ValidationError("Normalized identity or location exceeds allowed length.")
        if (
            duplicate_prospect(self.name_key, self.location_key, self.registration_key)
            .exclude(pk=self.pk)
            .exists()
        ):
            raise ValidationError("This institutional identity and location already exists.")
        if self.verified_on and self.verified_on > timezone.localdate():
            raise ValidationError({"verified_on": "Verification cannot be future-dated."})
        if (
            self.status not in (self.Status.RESEARCH, self.Status.SUPPRESSED, self.Status.CLOSED)
            and not self.verified_on
        ):
            raise ValidationError({"verified_on": "Verify the institution before progressing."})
        if (self.public_email or self.public_phone) and not (
            self.contact_source and self.verified_on
        ):
            raise ValidationError(
                "Organizational contact details require public source and verification date."
            )
        if self.public_phone and not re.fullmatch(r"\+?[0-9 ()-]{7,40}", self.public_phone):
            raise ValidationError({"public_phone": "Enter a published institutional number."})
        if self.decision_maker_name or self.decision_maker_title:
            if not (
                self.decision_maker_name
                and self.decision_maker_title
                and self.decision_maker_source
                and self.verified_on
            ):
                raise ValidationError(
                    "Decision-maker must have a documented officially listed name, title and verified source."
                )
        if self.producer_estimate is not None or self.passport_estimate is not None:
            if not self.estimate_basis.strip() or not self.estimate_source:
                raise ValidationError(
                    "Estimates require documented basis and source; leave them unknown otherwise."
                )
        if (self.gi_product or self.gi_reference) and not self.gi_source:
            raise ValidationError({"gi_source": "GI association requires a source."})
        if self.score and not self.score_basis.strip():
            raise ValidationError({"score_basis": "Document the scoring basis."})
        if self.owner_id and not (self.owner.is_staff and self.owner.is_active):
            raise ValidationError({"owner": "Assign an active staff owner."})
        if (
            self.pk
            and Prospect.objects.filter(pk=self.pk, status=self.Status.SUPPRESSED).exists()
            and self.status != self.Status.SUPPRESSED
        ):
            raise ValidationError("Suppressed prospects cannot be reopened by ordinary editing.")

    def save(self, *args, **kwargs):
        self.full_clean()
        if kwargs.get("update_fields"):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                "name_key",
                "location_key",
                "registration_key",
            }
        super().save(*args, **kwargs)


class Campaign(Validated):
    name = models.CharField(max_length=150, unique=True)
    purpose = models.TextField()
    active = models.BooleanField(
        default=False, help_text="Planning only; this does not schedule or send messages."
    )
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError("End date must follow campaign start.")

    def __str__(self):
        return self.name


class Suppression(Validated):
    class Scope(models.TextChoices):
        INSTITUTION = "institution", "Institution"
        EMAIL = "email", "Email"
        PHONE = "phone", "Telephone"

    prospect = models.ForeignKey(Prospect, on_delete=models.PROTECT, related_name="suppressions")
    scope = models.CharField(max_length=15, choices=Scope.choices, default=Scope.INSTITUTION)
    address_key = models.CharField(max_length=254, blank=True, editable=False)
    reason = models.CharField(max_length=300)
    source_reference = models.CharField(max_length=500, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["prospect", "scope", "address_key"], name="crm_unique_suppression"
            )
        ]
        indexes = [models.Index(fields=["scope", "address_key"])]

    def clean(self):
        if not self._state.adding:
            raise ValidationError("Suppression is append-only.")
        if self.prospect_id:
            if self.scope == self.Scope.EMAIL:
                self.address_key = normalize(self.prospect.public_email)
            elif self.scope == self.Scope.PHONE:
                self.address_key = re.sub(r"\D", "", self.prospect.public_phone)
            else:
                self.address_key = ""
        if (
            self.prospect_id
            and Suppression.objects.filter(
                prospect_id=self.prospect_id, scope=self.scope, address_key=self.address_key
            ).exists()
        ):
            raise ValidationError("This suppression is already recorded.")
        if self.scope != self.Scope.INSTITUTION and not self.address_key:
            raise ValidationError(
                "Record a documented contact address before suppressing this channel."
            )

    def save(self, *args, **kwargs):
        with transaction.atomic():
            prospect = Prospect.objects.select_for_update().get(pk=self.prospect_id)
            self.prospect = prospect
            super().save(*args, **kwargs)
            if self.scope == self.Scope.INSTITUTION:
                prospect.status = Prospect.Status.SUPPRESSED
                prospect.save(update_fields=["status", "updated_at"])


class ContactHistory(Validated):
    class Direction(models.TextChoices):
        OUTBOUND = "outbound", "Outbound (already sent)"
        INBOUND = "inbound", "Inbound (received)"
        INTERNAL = "internal", "Internal record"

    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        PHONE = "phone", "Telephone"
        FORM = "form", "Public contact form"
        MEETING = "meeting", "Meeting"
        OTHER = "other", "Other"

    prospect = models.ForeignKey(Prospect, on_delete=models.PROTECT, related_name="contact_history")
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, null=True, blank=True)
    direction = models.CharField(max_length=10, choices=Direction.choices)
    channel = models.CharField(max_length=10, choices=Channel.choices)
    occurred_at = models.DateTimeField()
    summary = models.TextField(
        help_text="Factual contact record only; this does not send communication."
    )
    outcome = models.CharField(max_length=250, blank=True)
    follow_up_on = models.DateField(null=True, blank=True)
    reference = models.CharField(max_length=300, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-occurred_at", "-pk"]
        indexes = [models.Index(fields=["prospect", "occurred_at"])]

    def clean(self):
        if not self._state.adding:
            raise ValidationError("Contact history is append-only.")
        if self.occurred_at and self.occurred_at > timezone.now():
            raise ValidationError("Contact history records actual events, not future sends.")
        if self.prospect_id and self.direction == self.Direction.OUTBOUND:
            if (
                self.prospect.status == Prospect.Status.SUPPRESSED
                or Suppression.objects.filter(
                    prospect=self.prospect, scope=Suppression.Scope.INSTITUTION
                ).exists()
            ):
                raise ValidationError("Institution is suppressed.")
            if self.channel == self.Channel.EMAIL:
                key = normalize(self.prospect.public_email)
            elif self.channel == self.Channel.PHONE:
                key = re.sub(r"\D", "", self.prospect.public_phone)
            else:
                key = ""
            if key and Suppression.objects.filter(scope=self.channel, address_key=key).exists():
                raise ValidationError("Contact channel is suppressed.")

    def save(self, *args, **kwargs):
        with transaction.atomic():
            self.prospect = Prospect.objects.select_for_update().get(pk=self.prospect_id)
            super().save(*args, **kwargs)


class CRMEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    prospect = models.ForeignKey(Prospect, on_delete=models.PROTECT, null=True, blank=True)
    action = models.CharField(max_length=40)
    count = models.PositiveIntegerField(default=1)
    occurred_at = models.DateTimeField(auto_now_add=True)
