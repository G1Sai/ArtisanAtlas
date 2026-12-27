"""Synthetic fixture and integrity check for an isolated CI PostgreSQL restore.

Never run against production. The marker and explicit opt-in must both match.
"""

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402

from atlas.models import Category, Entity, Kind, Passport, Relationship  # noqa: E402
from atlas.services import change_status  # noqa: E402


def guard():
    if os.getenv("ATLAS_SYNTHETIC_CI_RESTORE") != "1":
        raise SystemExit("This rehearsal is restricted to isolated CI.")
    if settings.DATABASES["default"]["NAME"] not in {"ci", "ci_restore"}:
        raise SystemExit("Refusing database outside the isolated CI rehearsal.")


def seed():
    user = get_user_model().objects.create_user(
        username="synthetic-restore-fixture", is_staff=True, is_superuser=True
    )
    p = Entity.objects.create(
        kind=Kind.PRODUCT, name="Synthetic backup product", category=Category.WOOD
    )
    m = Entity.objects.create(kind=Kind.MATERIAL_BATCH, name="Synthetic backup material")
    for entity in (p, m):
        passport = Passport.objects.create(entity=entity)
        change_status(passport.pk, user, Passport.Status.UNDER_REVIEW)
        change_status(passport.pk, user, Passport.Status.PUBLISHED)
    Relationship.objects.create(source=p, target=m, kind="contains", published=True)


def verify():
    product = Entity.objects.get(name="Synthetic backup product")
    material = Entity.objects.get(name="Synthetic backup material")
    passport = Passport.objects.publicly_visible().get(entity=product)
    assert passport.versions.count() == 2
    assert passport.issuance.issued_by.username == "synthetic-restore-fixture"
    assert (
        Relationship.objects.publicly_visible().filter(source=product, target=material).count() == 1
    )
    print("Isolated restore: passport, issuance, versions and relationship verified.")


guard()
if os.getenv("ATLAS_RESTORE_ACTION") == "seed":
    seed()
verify()
