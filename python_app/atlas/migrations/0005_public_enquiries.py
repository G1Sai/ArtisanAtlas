import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("atlas", "0004_assistant_draft_access")]
    operations = [
        migrations.CreateModel(
            name="PublicEnquiry",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("purpose", models.CharField(max_length=32, choices=[("general", "General"), ("experience-visitor", "Experience visitor"), ("experience-host", "Experience host"), ("sales", "Sales"), ("enterprise", "Enterprise quotation"), ("artisan", "Artisan onboarding"), ("farmer", "Farmer onboarding"), ("partnership", "Partnership"), ("correction", "Provenance correction"), ("consent-withdrawal", "Consent withdrawal")])),
                ("name", models.CharField(max_length=100)),
                ("email", models.EmailField(max_length=254)),
                ("message", models.TextField(max_length=2000)),
                ("craft_region", models.CharField(blank=True, max_length=180)),
                ("preferred_date", models.CharField(blank=True, max_length=100)),
                ("party_size", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("acknowledged_privacy", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
            ],
        ),
        migrations.CreateModel(
            name="PublicEnquiryRateBucket",
            fields=[
                ("day", models.DateField(primary_key=True, serialize=False)),
                ("count", models.PositiveIntegerField(default=0)),
            ],
        ),
    ]
