"""Explicitly create or rotate an administrator password from protected settings."""

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from apps.accounts.models import UserModel


class Command(BaseCommand):
    help = "Explicitly provision or rotate a superuser from DRD_ADMIN_EMAIL/PASSWORD."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        if not options["apply"]:
            raise CommandError("Explicit --apply required.")
        cfg = settings.APP_CONFIG
        email, password = cfg.admin_email, cfg.admin_password
        try:
            validate_email(email)
            if len(password) < 16:
                raise ValidationError("Password must be at least 16 characters.")
            user = UserModel.objects.filter(email__iexact=email).first()
            if user and (not user.is_superuser or not user.is_active):
                raise ValidationError("Existing account is not an active superuser.")
            validate_password(password, user or UserModel(email=email))
        except ValidationError as exc:
            raise CommandError("Invalid administrator configuration or password policy.") from exc
        if user is None:
            UserModel.objects.create_superuser(email=email, password=password)
        else:
            user.set_password(password)
            user.save(update_fields=["password", "updated_at"])
        self.stdout.write(
            self.style.SUCCESS("Administrator configured. Remove password from .env.")
        )
