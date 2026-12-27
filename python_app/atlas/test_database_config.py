from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.database import postgres_from_url


class DatabaseURLTests(SimpleTestCase):
    def test_neon_uri_tls_and_channel_binding(self):
        db = postgres_from_url(
            "postgresql://staging_user:test%40fixture@synthetic-pooler.aws.neon.tech/test_db?sslmode=require&channel_binding=require",
            staging=True,
        )
        self.assertEqual(db["HOST"], "synthetic-pooler.aws.neon.tech")
        self.assertEqual(db["PASSWORD"], "test@fixture")
        self.assertEqual(db["OPTIONS"], {"sslmode": "require", "channel_binding": "require"})

    def test_insecure_or_ambiguous_urls_fail_without_echoing_password(self):
        for uri in (
            "postgresql://test:fake-secret@local.invalid/db?sslmode=disable",
            "postgresql://test:fake-secret@local.invalid/db?sslmode=require&sslmode=disable",
            "postgresql://test:fake-secret@local.invalid/db?other=value",
            "postgresql://test:fake-secret@local.invalid/db#fragment",
            "mysql://test:fake-secret@local.invalid/db",
        ):
            with self.subTest(uri=uri), self.assertRaises(ImproperlyConfigured) as error:
                postgres_from_url(uri, staging=True)
            self.assertNotIn("fake-secret", str(error.exception))
