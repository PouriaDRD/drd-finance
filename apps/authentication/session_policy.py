"""Time-only session revocation rules, independent of browser supplied data."""

from datetime import timedelta

PROTECTION_PERIOD = timedelta(hours=24)
ACTIVITY_INTERVAL = timedelta(minutes=5)


def may_revoke(actor, target, now):
    """An older session can revoke a newer one; otherwise wait 24 hours.

    Equal timestamps are not evidence of seniority. Self logout is a separate
    Django endpoint, never subject to this inter-session policy.
    """
    return (
        actor.id != target.id
        and actor.user_id == target.user_id
        and actor.revoked_at is None
        and target.revoked_at is None
        and actor.created_at <= now
        and target.created_at <= now
        and (actor.created_at < target.created_at or now >= actor.created_at + PROTECTION_PERIOD)
    )
