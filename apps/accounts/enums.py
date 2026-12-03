"""Canonical account role and lifecycle vocabulary."""

from django.db import models


class UserRole(models.TextChoices):
    """Application role does not replace Django object permissions."""

    USER = "user", "User"
    ADMIN = "admin", "Admin"
    SUPERUSER = "superuser", "Superuser"


class UserStatus(models.TextChoices):
    """Preserve the existing finance account lifecycle values."""

    ACTIVE = "active", "Active"
    BANNED = "banned", "Banned"
    DELETED = "deleted", "Deleted"
