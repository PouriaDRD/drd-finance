"""Private registry of authenticated Django database sessions.

The public UUID is not a credential. Never expose the internal session key or
session authentication fingerprint in templates, logs, APIs or Django admin.
"""

import uuid

from django.conf import settings
from django.db import models


class AccountSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    session_key = models.CharField(max_length=40, unique=True, editable=False)
    auth_fingerprint = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField()
    last_seen_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    legacy = models.BooleanField(default=False)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    browser = models.CharField(max_length=100, blank=True, default="")
    operating_system = models.CharField(max_length=100, blank=True, default="")
    device = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        db_table = "account_sessions"
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(fields=["user", "revoked_at", "created_at"], name="acc_session_owner_time")
        ]
