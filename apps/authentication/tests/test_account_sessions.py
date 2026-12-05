"""Database-session ownership, protection, rotation and replay regressions."""

from datetime import timedelta
from importlib import import_module
from unittest.mock import patch
from types import SimpleNamespace

from django.apps import apps
from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserModel
from apps.authentication.models import AccountSession, LoginHistoryModel
from apps.authentication.sessions import rotate_binding

PASSWORD = "Synthetic-session-fixture-521!"
UA = "Mozilla Windows NT 10.0 Chrome/123.0 Safari/537.36"


class AccountSessionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user("session-owner@example.invalid", PASSWORD)
        cls.other = UserModel.objects.create_user("session-other@example.invalid", PASSWORD)

    def sign_in(self, user=None, *, age=0, ip="198.51.100.10", enforce_csrf=False):
        client = Client(enforce_csrf_checks=enforce_csrf)
        user = user or self.owner
        if enforce_csrf:
            client.get(reverse("login"))
        data = {"username": user.email, "password": PASSWORD}
        if enforce_csrf:
            data["csrfmiddlewaretoken"] = client.cookies[settings.CSRF_COOKIE_NAME].value
        response = client.post(reverse("login"), data, REMOTE_ADDR=ip, HTTP_USER_AGENT=UA)
        self.assertEqual(response.status_code, 302)
        key = client.session.session_key
        row = AccountSession.objects.get(session_key=key, user=user)
        self.assertEqual(row.ip_address, ip)
        self.assertEqual(row.browser, "Chrome 123.0")
        if age:
            AccountSession.objects.filter(pk=row.pk).update(
                created_at=timezone.now() - timedelta(hours=age)
            )
            row.refresh_from_db()
        return client, row

    def revoke(self, client, row, **data):
        return client.post(reverse("session_revoke", args=[row.pk]), {"confirm": "1", **data})

    def test_old_session_revokes_new_and_cookie_replay_is_blocked(self):
        old, _ = self.sign_in(age=2)
        new, target = self.sign_in()
        backing = Session.objects.get(session_key=target.session_key)
        response = self.revoke(old, target)
        self.assertEqual(response.status_code, 302)
        target.refresh_from_db()
        self.assertIsNotNone(target.revoked_at)
        self.assertFalse(Session.objects.filter(session_key=target.session_key).exists())
        self.assertEqual(new.get(reverse("dashboard")).status_code, 302)
        # Even if an in-flight write or manual DB operation restores a backing
        # row, the revoked registry binding cannot authorize it again.
        backing.save(force_insert=True)
        replay = Client()
        replay.cookies[settings.SESSION_COOKIE_NAME] = target.session_key
        self.assertEqual(replay.get(reverse("dashboard")).status_code, 302)
        self.assertEqual(old.get(reverse("dashboard")).status_code, 200)

    def test_newest_cannot_revoke_older_until_boundary(self):
        old, target = self.sign_in(age=72)
        new, actor = self.sign_in(age=23)
        self.assertEqual(self.revoke(new, target).status_code, 403)
        self.assertTrue(Session.objects.filter(session_key=target.session_key).exists())
        boundary = actor.created_at + timedelta(hours=24)
        with patch("apps.authentication.sessions.timezone.now", return_value=boundary):
            self.assertEqual(self.revoke(new, target).status_code, 302)
        self.assertEqual(old.get(reverse("dashboard")).status_code, 302)

    def test_foreign_self_and_unconfirmed_requests_are_denied(self):
        client, actor = self.sign_in(age=48)
        other, target = self.sign_in(self.other)
        newer, allowed = self.sign_in()
        self.assertEqual(self.revoke(client, target).status_code, 404)
        self.assertEqual(self.revoke(client, actor).status_code, 403)
        self.assertEqual(client.get(reverse("session_revoke", args=[allowed.pk])).status_code, 405)
        self.assertEqual(
            client.post(reverse("session_revoke", args=[allowed.pk]), {}).status_code, 403
        )
        self.assertEqual(other.get(reverse("dashboard")).status_code, 200)
        self.assertEqual(newer.get(reverse("dashboard")).status_code, 200)

    def test_csrf_required_for_remote_logout(self):
        client, _ = self.sign_in(age=48, enforce_csrf=True)
        _, target = self.sign_in()
        self.assertEqual(self.revoke(client, target).status_code, 403)
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertEqual(self.revoke(client, target, csrfmiddlewaretoken=token).status_code, 302)

    def test_self_logout_unrestricted_and_recorded(self):
        client, row = self.sign_in()
        self.assertEqual(client.post(reverse("logout")).status_code, 302)
        row.refresh_from_db()
        self.assertIsNotNone(row.revoked_at)
        self.assertFalse(Session.objects.filter(session_key=row.session_key).exists())

    def test_password_change_preserves_current_age_and_invalidates_other_sessions(self):
        old, _ = self.sign_in(age=48)
        new, actor = self.sign_in(age=2)
        replacement = "Synthetic-replacement-871!"
        response = new.post(
            reverse("password_change"),
            {"old_password": PASSWORD, "new_password1": replacement, "new_password2": replacement},
        )
        self.assertEqual(response.status_code, 302)
        before = actor.session_key
        original_age = actor.created_at
        actor.refresh_from_db()
        self.assertNotEqual(actor.session_key, before)
        self.assertEqual(actor.created_at, original_age)
        self.assertEqual(actor.session_key, new.session.session_key)
        self.assertEqual(old.get(reverse("dashboard")).status_code, 302)
        self.assertEqual(new.get(reverse("profile")).context["session_count"], 1)

    def test_revoked_binding_cannot_follow_rotation(self):
        actor, _ = self.sign_in(age=48)
        _, target = self.sign_in()
        self.assertEqual(self.revoke(actor, target).status_code, 302)
        self.assertFalse(rotate_binding(target, target.session_key, "z" * 32, self.owner))

    def test_missing_registry_fails_closed(self):
        client, row = self.sign_in()
        row.delete()
        self.assertEqual(client.get(reverse("dashboard")).status_code, 302)
        self.assertNotIn(SESSION_KEY, client.session)

    def test_expired_and_foreign_sessions_hidden_and_no_private_keys_rendered(self):
        client, own = self.sign_in(age=48)
        _, visible = self.sign_in(ip="2001:db8::5")
        _, foreign = self.sign_in(self.other, ip="203.0.113.67")
        _, expired = self.sign_in(ip="203.0.113.68")
        Session.objects.filter(session_key=expired.session_key).update(
            expire_date=timezone.now() - timedelta(seconds=1)
        )
        # Foreign IP must never enter login history or the device list.
        response = client.get(reverse("profile"))
        self.assertContains(response, "نشست‌های فعال")
        self.assertEqual(response.context["session_count"], 2)
        self.assertContains(response, "2001:db8::5")
        self.assertNotContains(response, "203.0.113.67")
        for row in (own, visible, foreign, expired):
            self.assertNotContains(response, row.session_key)
            self.assertNotContains(response, row.auth_fingerprint)
        self.assertNotContains(response, "تقریبی")
        self.assertContains(response, "آدرس IP")
        dashboard = client.get(reverse("dashboard"))
        self.assertContains(dashboard, "2001:db8::5")
        self.assertNotContains(dashboard, "203.0.113.67")
        self.assertContains(dashboard, "Chrome 123.0")
        self.assertNotContains(dashboard, "Chrome/123.0")

    def test_legacy_history_metadata_is_read_only(self):
        client, _ = self.sign_in()
        row = LoginHistoryModel.objects.create(user=self.owner, user_agent=UA, is_successful=True)
        for route in ("profile", "dashboard"):
            page = client.get(reverse(route))
            self.assertContains(page, "Chrome 123.0")
            self.assertContains(page, "Windows NT 10.0")
            self.assertNotContains(page, "تقریبی")
        row.refresh_from_db()
        self.assertIsNone(row.ip_address)
        self.assertIsNone(row.browser)

    def test_upgrade_registers_legacy_sessions_without_forging_age_or_ip(self):
        store = SessionStore()
        store[SESSION_KEY] = str(self.owner.pk)
        store[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
        store[HASH_SESSION_KEY] = self.owner.get_session_auth_hash()
        store.save()
        valid = store.session_key
        anonymous = SessionStore()
        anonymous["synthetic"] = True
        anonymous.save()
        invalid = SessionStore()
        invalid[SESSION_KEY] = str(self.owner.pk)
        invalid[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
        invalid[HASH_SESSION_KEY] = "not-valid"
        invalid.save()
        # Execute the real migration function using the equivalent current model
        # state. Full migration-from-I03 is an additional installer gate.
        migration = import_module("apps.authentication.migrations.0002_account_session")
        migration.register_existing(apps, SimpleNamespace(connection=connection))
        self.assertEqual(AccountSession.objects.count(), 1)
        row = AccountSession.objects.get(session_key=valid)
        self.assertTrue(row.legacy)
        self.assertIsNone(row.ip_address)
        self.assertIsNone(row.last_seen_at)
        client = Client()
        client.cookies[settings.SESSION_COOKIE_NAME] = valid
        self.assertEqual(
            client.get(
                reverse("profile"), REMOTE_ADDR="198.51.100.78", HTTP_USER_AGENT=UA
            ).status_code,
            200,
        )
        row.refresh_from_db()
        self.assertEqual(row.ip_address, "198.51.100.78")
        self.assertTrue(row.legacy)


# TransactionTestCase permits SQLite's schema editor outside TestCase's outer
# transaction. Prove the actual migration works on an existing I03 schema.
class SessionUpgradeMigrationTests(TransactionTestCase):
    def test_existing_database_session_survives_migration(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        executor.migrate([("authentication", "0001_initial")])
        user = UserModel.objects.create_user("upgrade-session@example.invalid", PASSWORD)
        store = SessionStore()
        store[SESSION_KEY] = str(user.pk)
        store[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
        store[HASH_SESSION_KEY] = user.get_session_auth_hash()
        store.save()
        key = store.session_key
        before = Session.objects.get(session_key=key).session_data
        MigrationExecutor(connection).migrate(latest)
        row = AccountSession.objects.get(session_key=key)
        self.assertTrue(row.legacy)
        self.assertIsNone(row.ip_address)
        self.assertEqual(Session.objects.get(session_key=key).session_data, before)
        client = Client()
        client.cookies[settings.SESSION_COOKIE_NAME] = key
        self.assertEqual(client.get(reverse("profile")).status_code, 200)
