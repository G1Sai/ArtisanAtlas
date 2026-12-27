"""PostgreSQL-only transactional MVP gates, using independent connections."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection
from django.test import TransactionTestCase

from .models import Category, Entity, Kind, Passport, PassportIssuance, Relationship
from .services import change_status


@skipUnless(connection.vendor == "postgresql", "requires PostgreSQL row-level locking")
class PostgresConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.actor = get_user_model().objects.create_superuser("synthetic-pg-operator", password=None)
        Category.objects.get_or_create(slug="woodcraft", defaults={"name": "Woodcraft"})

    def run_concurrently(self, fn):
        barrier = Barrier(2)

        def worker(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return fn(index)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker, index) for index in range(2)]
            return [future.result(timeout=30) for future in futures]

    def test_two_issuers_create_exactly_one_issuance(self):
        entity = Entity.objects.create(kind=Kind.PRODUCT, name="Concurrent fixture", category="woodcraft")
        passport = Passport.objects.create(entity=entity)
        change_status(passport.pk, self.actor, Passport.Status.UNDER_REVIEW)

        def publish(_):
            actor = get_user_model().objects.get(pk=self.actor.pk)
            return change_status(passport.pk, actor, Passport.Status.PUBLISHED).public_id

        self.assertEqual(self.run_concurrently(publish), [passport.public_id, passport.public_id])
        self.assertEqual(PassportIssuance.objects.filter(passport=passport).count(), 1)
        self.assertEqual(passport.versions.count(), 2)

    def test_concurrent_opposite_ancestry_edges_do_not_create_cycle(self):
        a = Entity.objects.create(kind=Kind.MATERIAL_BATCH, name="Synthetic batch A")
        b = Entity.objects.create(kind=Kind.MATERIAL_BATCH, name="Synthetic batch B")

        def create(index):
            source, target = (a, b) if index == 0 else (b, a)
            try:
                Relationship.objects.create(source=source, target=target, kind="derived_from")
                return "accepted"
            except ValidationError:
                return "rejected"

        self.assertCountEqual(self.run_concurrently(create), ["accepted", "rejected"])
        self.assertEqual(Relationship.objects.filter(kind="derived_from").count(), 1)
