"""Real CSRF middleware, private GET return, and fail-closed login navigation."""

from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.authentication.models import AccountSession, LoginHistoryModel

PASSWORD = "Synthetic-login-nav-831!"


class LoginNavigationHotfixTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = UserModel.objects.create_user("login-nav@example.invalid", PASSWORD)

    def credentials(self, token, target):
        return {
            "username": self.user.email,
            "password": PASSWORD,
            "csrfmiddlewaretoken": token,
            "next": target,
        }

    def prepare(self, target):
        client = Client(enforce_csrf_checks=True)
        response = client.get(target, secure=True)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(parse_qs(urlsplit(response.url).query)["next"], [target])
        page = client.get(response.url, secure=True)
        self.assertContains(page, f'action="{reverse("login")}"')
        self.assertContains(page, 'name="next"')
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        return client, token

    def submit(self, client, token, target, *, origin="https://testserver"):
        return client.post(
            reverse("login"), self.credentials(token, target), secure=True, HTTP_ORIGIN=origin
        )

    def test_guest_private_get_then_real_login_preserves_destination(self):
        for route in ("dashboard", "profile", "reports", "transactions", "panel_guide"):
            with self.subTest(route=route):
                target = reverse(route) + "?year=1405&month=9"
                client, token = self.prepare(target)
                response = self.submit(client, token, target)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, target)
                self.assertEqual(client.get(target, secure=True).status_code, 200)
                self.assertEqual(client.session[SESSION_KEY], str(self.user.pk))

    def test_stale_login_after_success_only_redirects_to_fresh_get(self):
        target = reverse("profile")
        client, old_token = self.prepare(target)
        self.assertEqual(self.submit(client, old_token, target).status_code, 302)
        key = client.session.session_key
        self.assertNotEqual(client.cookies[settings.CSRF_COOKIE_NAME].value, old_token)
        count = LoginHistoryModel.objects.filter(user=self.user).count()
        rejected = self.submit(client, old_token, target)
        self.assertEqual(rejected.status_code, 303)
        self.assertIn("no-store", rejected["Cache-Control"])
        self.assertEqual(urlsplit(rejected.url).path, reverse("login"))
        self.assertRedirects(
            client.get(rejected.url, secure=True), target, fetch_redirect_response=False
        )
        self.assertEqual(client.get(target, secure=True).status_code, 200)
        self.assertEqual(client.session.session_key, key)
        self.assertEqual(LoginHistoryModel.objects.filter(user=self.user).count(), count)

    def test_anonymous_stale_token_never_authenticates_until_resubmission(self):
        target = reverse("reports") + "?year=1405&month=9"
        client, old_token = self.prepare(target)
        # Syntactically valid but unrelated token, analogous to an old tab.
        client.cookies[settings.CSRF_COOKIE_NAME] = "A" * 32
        rejected = self.submit(client, old_token, target)
        self.assertEqual(rejected.status_code, 303)
        self.assertNotIn(SESSION_KEY, client.session)
        self.assertFalse(LoginHistoryModel.objects.filter(user=self.user).exists())
        page = client.get(rejected.url, secure=True)
        self.assertContains(page, "فرم ورود تازه‌سازی شد")
        self.assertEqual(page.context["next"], target)
        new_token = client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertEqual(self.submit(client, new_token, target).url, target)
        self.assertEqual(client.get(target, secure=True).status_code, 200)

    def test_missing_and_cross_origin_tokens_remain_forbidden(self):
        target = reverse("dashboard")
        client, token = self.prepare(target)
        self.assertEqual(self.submit(client, "", target).status_code, 403)
        self.assertEqual(self.submit(client, "bad", target).status_code, 403)
        self.assertEqual(
            self.submit(client, token, target, origin="https://foreign.invalid").status_code, 403
        )
        self.assertNotIn(SESSION_KEY, client.session)

    def test_unsafe_targets_fall_back_without_replaying_mutations(self):
        for target in (
            "//foreign.invalid/",
            "https://foreign.invalid/",
            "/%2Fforeign.invalid/",
            reverse("login"),
            reverse("logout"),
            reverse("transaction_bulk"),
            reverse("category_bulk"),
        ):
            with self.subTest(target=target):
                client = Client(enforce_csrf_checks=True)
                client.get(reverse("login"), secure=True)
                token = client.cookies[settings.CSRF_COOKIE_NAME].value
                response = self.submit(client, token, target)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse("dashboard"))

    def test_revoked_binding_preserves_private_get_not_the_old_session(self):
        target = reverse("reports") + "?year=1405&month=9"
        client, token = self.prepare(target)
        self.assertEqual(self.submit(client, token, target).status_code, 302)
        old_key = client.session.session_key
        AccountSession.objects.filter(session_key=old_key).delete()
        response = client.get(target, secure=True)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(parse_qs(urlsplit(response.url).query)["next"], [target])
        self.assertNotIn(SESSION_KEY, client.session)
        page = client.get(response.url, secure=True)
        self.assertEqual(page.context["next"], target)
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertEqual(self.submit(client, token, target).url, target)
        self.assertNotEqual(client.session.session_key, old_key)
        self.assertEqual(client.get(target, secure=True).status_code, 200)

    @override_settings(DEBUG=False)
    def test_shared_assets_versioned_and_public_html_revalidated(self):
        page = self.client.get(reverse("home"))
        self.assertContains(page, "css/navigation.css?v=1.0.3")
        self.assertContains(page, "css/p00-presentation.css?v=1.0.3")
        self.assertContains(page, "js/pwa.js?v=1.0.3")
        self.assertIn("no-cache", page["Cache-Control"])
        self.assertIn("no-store", self.client.get(reverse("login"))["Cache-Control"])
