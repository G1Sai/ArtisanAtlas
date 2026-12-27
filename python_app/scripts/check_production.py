"""Fail on deployment checks except deliberate opt-in domain-wide HSTS settings."""

import os
import sys
from pathlib import Path

import django
from django.core import checks

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings  # noqa: E402

assert not settings.DEBUG, "Production settings must disable DEBUG"
assert settings.SECURE_SSL_REDIRECT
assert settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE
assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"

# These policies affect every subdomain or require browser preload maintenance.
# Do not change them as part of a routine development deployment.
accepted = {"security.W005", "security.W021"}
messages = checks.run_checks(include_deployment_checks=True)
for message in messages:
    print(message)
unexpected = [
    message
    for message in messages
    if message.level >= checks.WARNING and message.id not in accepted
]
if unexpected:
    raise SystemExit(1)
print("No unexpected deployment check warnings or errors.")
