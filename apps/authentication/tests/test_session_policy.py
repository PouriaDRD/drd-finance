"""Pure permission matrix; runnable without a Django installation."""

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from apps.authentication.session_policy import may_revoke


class SessionAgePolicyTests(unittest.TestCase):
    now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)

    def row(self, identity, hours, *, owner=1, revoked=None):
        return SimpleNamespace(
            id=identity,
            user_id=owner,
            created_at=self.now - timedelta(hours=hours),
            revoked_at=revoked,
        )

    def test_oldest_can_revoke_newer_immediately(self):
        self.assertTrue(may_revoke(self.row(1, 2), self.row(2, 1), self.now))

    def test_newest_cannot_revoke_older_before_24_hours(self):
        self.assertFalse(may_revoke(self.row(1, 23.999), self.row(2, 72), self.now))

    def test_exact_24_hour_boundary(self):
        self.assertTrue(may_revoke(self.row(1, 24), self.row(2, 72), self.now))

    def test_both_mature_sessions_can_revoke_each_other(self):
        a, b = self.row(1, 30), self.row(2, 72)
        self.assertTrue(may_revoke(a, b, self.now))
        self.assertTrue(may_revoke(b, a, self.now))

    def test_same_timestamp_is_not_older(self):
        a, b = self.row(1, 0), self.row(2, 0)
        self.assertFalse(may_revoke(a, b, self.now))
        self.assertFalse(may_revoke(b, a, self.now))
        self.assertTrue(may_revoke(a, b, self.now + timedelta(hours=24)))

    def test_self_foreign_revoked_or_future_denied(self):
        a = self.row(1, 48)
        for b in (a, self.row(2, 1, owner=2), self.row(2, 1, revoked=self.now), self.row(2, -1)):
            with self.subTest(target=b.id):
                self.assertFalse(may_revoke(a, b, self.now))
        self.assertFalse(may_revoke(self.row(1, 48, revoked=self.now), self.row(2, 1), self.now))
