"""Register existing authenticated sessions conservatively, without changing cookies."""

import hashlib
import uuid

import django.db.models.deletion
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.db import migrations, models
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac


def register_existing(apps, schema_editor):
    Registry = apps.get_model("authentication", "AccountSession")
    Session = apps.get_model("sessions", "Session")
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    db = schema_editor.connection.alias
    now = timezone.now()
    decoder = SessionStore()
    salt = "django.contrib.auth.models.AbstractBaseUser.get_session_auth_hash"
    secrets = (settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS)
    # Django's signed session payload has no reliable creation timestamp. Give
    # every pre-upgrade session the same conservative age anchor, never infer
    # age from a login history row, expiry, user-agent or IP address.
    batch = []
    for session in Session.objects.using(db).filter(expire_date__gt=now).iterator(chunk_size=200):
        data = decoder.decode(session.session_data)
        if not isinstance(data, dict):
            continue
        try:
            owner = uuid.UUID(str(data.get("_auth_user_id", "")))
        except (ValueError, TypeError, AttributeError):
            continue
        stored_hash = data.get("_auth_user_hash")
        if (
            not isinstance(stored_hash, str)
            or data.get("_auth_user_backend") not in settings.AUTHENTICATION_BACKENDS
        ):
            continue
        user = User.objects.using(db).filter(pk=owner).values("password", "status").first()
        if not user or user["status"] != "active":
            continue
        hashes = [
            salted_hmac(salt, user["password"], secret=secret, algorithm="sha256").hexdigest()
            for secret in secrets
        ]
        if not any(constant_time_compare(stored_hash, value) for value in hashes):
            continue
        batch.append(
            Registry(
                user_id=owner,
                session_key=session.session_key,
                auth_fingerprint=hashlib.sha256(hashes[0].encode()).hexdigest(),
                created_at=now,
                legacy=True,
            )
        )
        if len(batch) == 200:
            Registry.objects.using(db).bulk_create(batch)
            batch.clear()
    if batch:
        Registry.objects.using(db).bulk_create(batch)


class Migration(migrations.Migration):
    dependencies = [
        ("authentication", "0001_initial"),
        ("sessions", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="AccountSession",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("session_key", models.CharField(editable=False, max_length=40, unique=True)),
                ("auth_fingerprint", models.CharField(editable=False, max_length=64)),
                ("created_at", models.DateTimeField()),
                ("last_seen_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("legacy", models.BooleanField(default=False)),
                ("ip_address", models.GenericIPAddressField(blank=True, null=True)),
                ("browser", models.CharField(blank=True, default="", max_length=100)),
                ("operating_system", models.CharField(blank=True, default="", max_length=100)),
                ("device", models.CharField(blank=True, default="", max_length=255)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                "db_table": "account_sessions",
                "ordering": ("-created_at", "-id"),
                "indexes": [
                    models.Index(
                        fields=["user", "revoked_at", "created_at"], name="acc_session_owner_time"
                    )
                ],
            },
        ),
        migrations.RunPython(register_existing, migrations.RunPython.noop),
    ]
