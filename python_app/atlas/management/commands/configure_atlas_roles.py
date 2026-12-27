"""Preview or reconcile least-privilege groups; never create user accounts."""

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from atlas.security_policy import ROLE_PERMISSIONS


class Command(BaseCommand):
    help = "Preview Atlas roles; use --apply only after backend enforcement is verified."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Reconcile the permissions of these specifically named groups.",
        )

    def handle(self, *args, **options):
        desired = set().union(*ROLE_PERMISSIONS.values())
        available = {
            permission.codename: permission
            for permission in Permission.objects.filter(content_type__app_label="atlas")
        }
        missing = desired.difference(available)
        for name, codenames in sorted(ROLE_PERMISSIONS.items()):
            self.stdout.write(f"{name}: {len(codenames)} permissions")
        if missing:
            self.stdout.write("Missing migrated permissions: " + ", ".join(sorted(missing)))
        if not options["apply"]:
            self.stdout.write("Preview only; no users or groups were changed.")
            return
        # Refuse to assign generic editing permissions until state/consent,
        # privileged services, admin field restrictions and MFA are wired
        # and tested. This setting is a deployment gate, not a UI control.
        if not getattr(settings, "ATLAS_ROLE_POLICY_ENFORCED", False):
            raise CommandError("Role enforcement gate is not enabled.")
        if missing:
            raise CommandError("Required custom and model permissions have not been migrated.")
        with transaction.atomic():
            for name, codenames in ROLE_PERMISSIONS.items():
                group, _ = Group.objects.get_or_create(name=name)
                group.permissions.set(available[code] for code in sorted(codenames))
        self.stdout.write(self.style.SUCCESS("Atlas groups reconciled. No users were assigned."))
