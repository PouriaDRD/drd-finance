"""Local operator-only administrator metadata and password changes."""

import getpass
import json
import sys
import warnings

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.enums import UserRole, UserStatus
from apps.accounts.models import UserModel


def eligible():
    return UserModel.objects.filter(
        is_superuser=True, role=UserRole.SUPERUSER, status=UserStatus.ACTIVE
    )


class Command(BaseCommand):
    help = "List administrator metadata or change one active superuser password interactively."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("list", "password"))
        parser.add_argument("--email")

    def handle(self, *args, **opts):
        if opts["action"] == "list":
            rows = UserModel.objects.filter(role__in=(UserRole.ADMIN, UserRole.SUPERUSER)).order_by(
                "email"
            )
            self.stdout.write(
                json.dumps(
                    list(rows.values("email", "role", "status", "is_superuser")), ensure_ascii=True
                )
            )
            return
        if not sys.stdin.isatty() or not sys.stderr.isatty():
            raise CommandError("Password changes require a private interactive terminal.")
        email = (opts.get("email") or "").strip().lower()
        if not email or not eligible().filter(email=email).exists():
            raise CommandError("An active superuser is required.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                first = getpass.getpass("New password: ")
                second = getpass.getpass("Repeat password: ")
            except (EOFError, KeyboardInterrupt, getpass.GetPassWarning) as exc:
                raise CommandError("Password change cancelled.") from exc
        if first != second or len(first) < 16:
            raise CommandError("Passwords must match and contain at least 16 characters.")
        with transaction.atomic():
            user = eligible().select_for_update().filter(email=email).first()
            if user is None:
                raise CommandError("Administrator state changed; no password updated.")
            try:
                validate_password(first, user)
            except ValidationError as exc:
                raise CommandError("Password rejected by policy.") from exc
            user.set_password(first)
            user.save(update_fields=["password", "updated_at"])
        self.stdout.write("Administrator password updated.")
