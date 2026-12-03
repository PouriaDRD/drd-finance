"""Email-based identity preserving legacy UUIDs and password hashes."""

import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models

from apps.accounts.enums import UserRole, UserStatus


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
        extra_fields.setdefault("role", UserRole.SUPERUSER)
        extra_fields.setdefault("status", UserStatus.ACTIVE)
        if (
            not extra_fields["is_superuser"]
            or extra_fields["status"] != UserStatus.ACTIVE
            or extra_fields["role"] != UserRole.SUPERUSER
        ):
            raise ValueError("Superuser must be active and have the superuser role.")
        return self.create_user(email, password, **extra_fields)


class UserModel(AbstractBaseUser, PermissionsMixin):
    """The shared account identity and authorization state."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    email_verified = models.BooleanField(default=False)
    name = models.CharField(max_length=255, null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=UserStatus.choices, default=UserStatus.ACTIVE, db_index=True
    )
    role = models.CharField(
        max_length=20, choices=UserRole.choices, default=UserRole.USER, db_index=True
    )
    referred_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="referrals"
    )
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = UserManager()
    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []

    @property
    def is_active(self) -> bool:
        """Only active identities may authenticate."""
        return self.status == UserStatus.ACTIVE

    @property
    def is_staff(self) -> bool:
        """Staff access never replaces Django's model permissions."""
        return self.is_superuser or self.role in {UserRole.ADMIN, UserRole.SUPERUSER}

    def __str__(self) -> str:
        return self.email

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(role__in=UserRole.values), name="acc_user_role_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=UserStatus.values), name="acc_user_status_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(referred_by__isnull=True)
                | ~models.Q(referred_by=models.F("id")),
                name="acc_user_no_self_ref",
            ),
        ]
