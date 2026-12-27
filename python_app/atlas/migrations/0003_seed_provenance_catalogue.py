from django.db import migrations

CATEGORIES = (
    ("textiles", "Textiles and apparel"),
    ("woodcraft", "Woodcraft and furniture"),
    ("food", "Food and beverages"),
    ("agriculture", "Agricultural produce"),
    ("pottery", "Pottery and ceramics"),
    ("metalcraft", "Metalcraft and jewellery"),
    ("natural", "Natural products"),
    ("other", "Other products"),
)

# Optional, editable starting definitions; no product-specific claims or data.
DEFINITIONS = {
    "textiles": (
        ("fibre-composition", "Fibre composition", "text"),
        ("weaving-method", "Weaving method", "text"),
        ("dyes", "Dyes", "text"),
        ("dimensions", "Dimensions", "text"),
    ),
    "woodcraft": (
        ("timber-species", "Timber species", "text"),
        ("source-reference", "Source reference", "reference"),
        ("treatments", "Treatments", "text"),
        ("finishes", "Finishes", "text"),
    ),
    "food": (
        ("ingredients", "Ingredients", "text"),
        ("allergens", "Allergens", "text"),
        ("manufacturing-date", "Manufacturing date", "date"),
        ("best-before-date", "Best-before date", "date"),
        ("food-safety-reference", "Food safety reference", "text"),
    ),
}


def forwards(apps, schema_editor):
    Category = apps.get_model("atlas", "Category")
    AttributeDefinition = apps.get_model("atlas", "AttributeDefinition")
    Entity = apps.get_model("atlas", "Entity")
    AncestryLock = apps.get_model("atlas", "AncestryLock")
    alias = schema_editor.connection.alias
    for slug, name in CATEGORIES:
        category, _ = Category.objects.using(alias).get_or_create(
            slug=slug, defaults={"name": name}
        )
        for key, label, field_type in DEFINITIONS.get(slug, ()):
            AttributeDefinition.objects.using(alias).get_or_create(
                category=category,
                key=key,
                defaults={"label": label, "field_type": field_type, "public": False},
            )
    # Preserve old category slugs and all existing entity/passport identifiers.
    for slug in (
        Entity.objects.using(alias)
        .exclude(category="")
        .values_list("category", flat=True)
        .distinct()
    ):
        category, _ = Category.objects.using(alias).get_or_create(
            slug=slug, defaults={"name": slug.replace("-", " ").title()}
        )
        Entity.objects.using(alias).filter(category=slug, category_definition__isnull=True).update(
            category_definition=category
        )
    AncestryLock.objects.using(alias).get_or_create(pk=1)


class Migration(migrations.Migration):
    dependencies = [("atlas", "0002_provenance_domain")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
