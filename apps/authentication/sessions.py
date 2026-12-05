"""Owner-scoped session tracking and revocation for the Django DB backend."""

import hashlib
from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.utils import timezone

from apps.core.security.client_info import login_metadata

from .models import AccountSession
from .session_policy import ACTIVITY_INTERVAL, may_revoke


def fingerprint(user):
    return hash_fingerprint(user.get_session_auth_hash())


def hash_fingerprint(auth_hash):
    return hashlib.sha256(auth_hash.encode()).hexdigest()


def metadata(request):
    values = login_metadata(request.META, trust_proxy=settings.APP_CONFIG.trust_proxy)
    return {name: values[name] or "" for name in ("browser", "operating_system", "device")} | {
        "ip_address": values["ip_address"]
    }


def register_session(request, user):
    """Called by Django after successful authentication, including registrations."""
    if request.session.session_key is None:
        request.session.save()
    key = request.session.session_key
    now = timezone.now()
    with transaction.atomic():
        row, created = AccountSession.objects.get_or_create(
            session_key=key,
            defaults={
                "user": user,
                "auth_fingerprint": fingerprint(user),
                "created_at": now,
                "last_seen_at": now,
                **metadata(request),
            },
        )
        if not created and (
            row.user_id != user.pk
            or row.revoked_at is not None
            or row.auth_fingerprint != fingerprint(user)
        ):
            request.session.flush()
            raise PermissionDenied
        # Prune only long-inactive rows without a live backing Django session.
        # Unknown keys are always rejected, so pruning cannot reauthorize one.
        live = Session.objects.filter(session_key=OuterRef("session_key"), expire_date__gt=now)
        cutoff = now - timedelta(days=30)
        AccountSession.objects.filter(user=user, created_at__lt=cutoff).filter(
            Q(last_seen_at__lt=cutoff) | Q(last_seen_at__isnull=True)
        ).filter(Q(revoked_at__lt=cutoff) | Q(revoked_at__isnull=True)).filter(
            ~Exists(live)
        ).delete()
    return row


def track_logout(request, user):
    if user is not None and user.is_authenticated and request.session.session_key:
        AccountSession.objects.filter(
            user=user, session_key=request.session.session_key, revoked_at__isnull=True
        ).update(revoked_at=timezone.now())


def bound_session(user, key):
    return AccountSession.objects.filter(
        user=user, session_key=key, revoked_at__isnull=True
    ).first()


def rotate_binding(row, old_key, new_key, user, *, auth_hash=None):
    """Only a still-active binding can follow Django's legitimate key rotation."""
    if not new_key or (auth_hash is not None and (not isinstance(auth_hash, str) or not auth_hash)):
        return False
    digest = fingerprint(user) if auth_hash is None else hash_fingerprint(auth_hash)
    return (
        AccountSession.objects.filter(
            pk=row.pk, user=user, session_key=old_key, revoked_at__isnull=True
        ).update(session_key=new_key, auth_fingerprint=digest)
        == 1
    )


def record_activity(row, request, now):
    if row.last_seen_at is not None and row.last_seen_at > now - ACTIVITY_INTERVAL:
        return True
    values = {"last_seen_at": now}
    if row.legacy and row.last_seen_at is None:
        values.update(metadata(request))
    changed = (
        AccountSession.objects.filter(
            pk=row.pk, session_key=row.session_key, revoked_at__isnull=True
        ).update(**values)
        == 1
    )
    if changed:
        for name, value in values.items():
            setattr(row, name, value)
    return changed


def active_sessions(user, now):
    live = Session.objects.filter(session_key=OuterRef("session_key"), expire_date__gt=now)
    return AccountSession.objects.filter(
        user=user, revoked_at__isnull=True, auth_fingerprint=fingerprint(user)
    ).filter(Exists(live))


@transaction.atomic
def revoke_session(user, actor_id, actor_key, target_id):
    """Serialize permission checks and invalidate the target backing session.

    PostgreSQL locks both records in a deterministic order; SQLite's writer
    serialization rejects competing write snapshots. No retry can grant access.
    """
    now = timezone.now()
    rows = {
        row.pk: row
        for row in AccountSession.objects.select_for_update()
        .filter(user=user, pk__in=[actor_id, target_id])
        .order_by("pk")
    }
    actor = rows.get(actor_id)
    target = rows.get(target_id)
    if target is None:
        raise Http404
    expected = fingerprint(user)
    if (
        actor is None
        or actor.session_key != actor_key
        or actor.auth_fingerprint != expected
        or target.auth_fingerprint != expected
        or not Session.objects.filter(session_key=actor_key, expire_date__gt=now).exists()
        or not may_revoke(actor, target, now)
    ):
        raise PermissionDenied
    changed = AccountSession.objects.filter(
        pk=target.pk, session_key=target.session_key, revoked_at__isnull=True
    ).update(revoked_at=now)
    if changed != 1:
        raise PermissionDenied
    Session.objects.filter(session_key=target.session_key).delete()
