"""Email-based identity preserving legacy UUIDs and password hashes."""

import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models


class UserManager(BaseUserManager):
    """Create normalized email identities without storing raw passwords."""

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("Email is required.")
        user = self.model(email=self.normalize_email(email).strip().lower(), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", "superuser")
        extra_fields.setdefault("status", "active")
        if (
            not extra_fields["is_superuser"]
            or extra_fields["status"] != "active"
            or extra_fields["role"] != "superuser"
        ):
            raise ValueError("Superuser must be active and have the superuser role.")
        return self.create_user(email, password, **extra_fields)


class UserModel(AbstractBaseUser, PermissionsMixin):
    """A financial account; role and status retain legacy semantics."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    email_verified = models.BooleanField(default=False)
    name = models.CharField(max_length=255, null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=[("active", "Active"), ("banned", "Banned"), ("deleted", "Deleted")],
        default="active",
        db_index=True,
    )
    role = models.CharField(
        max_length=20,
        choices=[("user", "User"), ("admin", "Admin"), ("superuser", "Superuser")],
        default="user",
        db_index=True,
    )
    referred_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="referrals"
    )
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = UserManager()
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    @property
    def is_staff(self) -> bool:
        return self.is_superuser or self.role in {"admin", "superuser"}

    def __str__(self) -> str:
        return self.email

    class Meta:
        ordering = ("-created_at",)
