"""Direct authentication-app tests: forms, session boundaries and login metadata."""

from dataclasses import replace
from types import SimpleNamespace

from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.authentication.forms import LoginForm, RegisterForm
from apps.authentication.models import LoginHistoryModel
from apps.authentication.templatetags.login_activity import browser_label

PASSWORD = "Synthetic-auth-test-942!"


class AuthenticationWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = UserModel.objects.create_user("auth-direct@example.invalid", PASSWORD)
        cls.inactive = UserModel.objects.create_user(
            "auth-inactive@example.invalid", PASSWORD, status="banned"
        )

    def credentials(self, **overrides):
        return {"username": self.member.email, "password": PASSWORD, **overrides}

    def test_form_normalizes_email(self):
        form = LoginForm(data=self.credentials(username=" AUTH-DIRECT@EXAMPLE.INVALID "))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.get_user().pk, self.member.pk)

    def test_wrong_password_has_no_session_or_success_event(self):
        response = self.client.post(reverse("login"), self.credentials(password="wrong-password"))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(
            LoginHistoryModel.objects.filter(user=self.member, is_successful=True).exists()
        )

    def test_unknown_identity_has_no_session(self):
        response = self.client.post(
            reverse("login"), self.credentials(username="unknown-auth@example.invalid")
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_banned_identity_is_denied(self):
        response = self.client.post(
            reverse("login"), self.credentials(username=self.inactive.email)
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(
            LoginHistoryModel.objects.filter(user=self.inactive, is_successful=True).exists()
        )

    def test_success_login_rotates_session_and_records_owner(self):
        session = self.client.session
        session["synthetic_marker"] = True
        session.save()
        original = session.session_key
        response = self.client.post(
            reverse("login"),
            self.credentials(),
            HTTP_USER_AGENT="Fixture Chrome/123.0 Safari/537.36",
        )
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        self.assertNotEqual(self.client.session.session_key, original)
        self.assertEqual(self.client.session[SESSION_KEY], str(self.member.pk))
        history = LoginHistoryModel.objects.get(user=self.member, is_successful=True)
        self.assertIn("Chrome/123.0", history.user_agent)
        self.assertNotIn(PASSWORD, history.user_agent)

    def test_safe_local_redirect_is_respected(self):
        response = self.client.post(reverse("login"), self.credentials(next=reverse("profile")))
        self.assertRedirects(response, reverse("profile"), fetch_redirect_response=False)

    def test_external_redirect_is_rejected(self):
        response = self.client.post(
            reverse("login"), self.credentials(next="//external.example.invalid/")
        )
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)

    def test_login_rejects_missing_csrf(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post(reverse("login"), self.credentials()).status_code, 403)
        self.assertNotIn(SESSION_KEY, client.session)

    def test_authenticated_login_redirects_without_new_history(self):
        self.client.force_login(self.member)
        response = self.client.get(reverse("login"))
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        self.assertFalse(LoginHistoryModel.objects.filter(user=self.member).exists())

    def test_logout_requires_post_and_clears_session(self):
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertIn(SESSION_KEY, self.client.session)
        self.assertRedirects(
            self.client.post(reverse("logout")), reverse("home"), fetch_redirect_response=False
        )
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_disabled_registration(self):
        with override_settings(APP_CONFIG=replace(settings.APP_CONFIG, registration=False)):
            self.assertEqual(self.client.get(reverse("register")).status_code, 404)
            self.assertEqual(self.client.post(reverse("register"), {}).status_code, 404)

    def test_duplicate_email_rejected_case_insensitively(self):
        form = RegisterForm(
            data={
                "email": self.member.email.upper(),
                "name": "Synthetic",
                "password1": PASSWORD,
                "password2": PASSWORD,
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

    def test_password_mismatch_rejected(self):
        form = RegisterForm(
            data={
                "email": "new-auth@example.invalid",
                "name": "Synthetic",
                "password1": PASSWORD,
                "password2": "Different-auth-123!",
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("password2", form.errors)

    def test_register_ignores_submitted_elevation(self):
        with override_settings(APP_CONFIG=replace(settings.APP_CONFIG, registration=True)):
            response = self.client.post(
                reverse("register"),
                {
                    "email": "new-direct-auth@example.invalid",
                    "name": "Synthetic",
                    "password1": PASSWORD,
                    "password2": PASSWORD,
                    "role": "superuser",
                    "is_superuser": "1",
                    "status": "banned",
                },
            )
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        user = UserModel.objects.get(email="new-direct-auth@example.invalid")
        self.assertEqual(user.role, "user")
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertTrue(LoginHistoryModel.objects.filter(user=user, is_successful=True).exists())


class BrowserLabelTests(SimpleTestCase):
    def test_explicit_browser_wins(self):
        self.assertEqual(
            browser_label(SimpleNamespace(browser="Recorded", user_agent="Chrome/1")), "Recorded"
        )

    def test_overlapping_browser_tokens(self):
        for agent, expected in (
            ("Chrome/1 Edg/2 Safari/1", "Microsoft Edge"),
            ("Chrome/1 OPR/2 Safari/1", "Opera"),
            ("Chrome/1 SamsungBrowser/2", "Samsung Internet"),
            ("Firefox/2", "Firefox"),
            ("CriOS/2 Safari/1", "Chrome"),
            ("Safari/1", "Safari"),
        ):
            with self.subTest(agent=agent):
                self.assertEqual(
                    browser_label(SimpleNamespace(browser=None, user_agent=agent)),
                    expected + " (تقریبی)",
                )

    def test_unknown_does_not_expose_user_agent(self):
        for agent in (None, "<script>synthetic-private-UA</script>"):
            self.assertEqual(
                browser_label(SimpleNamespace(browser=None, user_agent=agent)), "ثبت نشده"
            )
