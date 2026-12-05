"""Real browser acceptance of two independent account sessions and responsive UI."""

import os
from concurrent.futures import ThreadPoolExecutor

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connections
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from apps.accounts.models import UserModel
from apps.authentication.models import AccountSession


class AccountSessionBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        self.password = "Browser-session-fixture-846!"
        self.owner = UserModel.objects.create_user(
            "browser-sessions@example.invalid", self.password
        )
        self.playwright = sync_playwright().start()
        self.addCleanup(self.playwright.stop)
        self.browser = self.playwright.chromium.launch(
            executable_path=os.environ["DRD_QA_BROWSER"], headless=True
        )
        self.addCleanup(self.browser.close)

    def new_session(self, *, mobile=False, javascript=True):
        context = self.browser.new_context(
            viewport={"width": 390 if mobile else 1440, "height": 844},
            java_script_enabled=javascript,
            user_agent=(
                "Mozilla Android 15 Mobile Chrome/123.0"
                if mobile
                else "Mozilla Windows NT 10.0 Chrome/123.0"
            ),
        )
        self.addCleanup(context.close)
        page = context.new_page()
        page.set_default_timeout(12000)
        page.goto(self.live_server_url + reverse("login"))
        page.locator('input[name="username"]').fill(self.owner.email)
        page.locator('input[name="password"]').fill(self.password)
        page.locator('form.auth-form button[type="submit"]').click()
        page.wait_for_url("**/panel/dashboard/")
        return page

    def go(self, page, route):
        response = page.goto(self.live_server_url + reverse(route), wait_until="load")
        self.assertEqual(response.status, 200)

    def test_old_browser_revokes_new_and_new_browser_is_locked(self):
        old = self.new_session()
        new = self.new_session(mobile=True, javascript=False)
        self.go(new, "profile")
        expect(new.locator(".session-current")).to_be_visible()
        expect(new.locator(".session-grid .session-protection")).to_have_count(1)
        expect(new.locator(".session-grid .session-revoke-action")).to_have_count(0)
        self.go(old, "profile")
        expect(old.locator(".session-grid .session-revoke-action")).to_have_count(1)
        old.locator(".session-grid .session-revoke-action").click()
        expect(old.locator(".session-grid .session-revoke-button")).to_be_visible()
        old.locator(".session-grid .session-revoke-button").click()
        old.wait_for_url("**/panel/account/#active-sessions")
        expect(old.locator(".session-empty")).to_be_visible()
        new.goto(self.live_server_url + reverse("dashboard"))
        expect(new.locator('input[name="username"]')).to_be_visible()

        def count():
            try:
                return AccountSession.objects.filter(
                    user=self.owner, revoked_at__isnull=False
                ).count()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            self.assertEqual(pool.submit(count).result(timeout=10), 1)

    def test_shared_login_table_and_cards_fit_both_themes(self):
        self.new_session(mobile=True)
        page = self.new_session()
        for route in ("profile", "dashboard"):
            self.go(page, route)
            expect(page.locator(".account-activity-table")).to_contain_text("آدرس IP")
            expect(page.locator(".account-activity-table")).to_contain_text("Chrome 123.0")
            expect(page.locator(".account-activity-table")).not_to_contain_text("تقریبی")
            for width in (320, 390, 768, 1440):
                page.set_viewport_size({"width": width, "height": 844})
                for theme in ("light", "dark"):
                    page.locator("html").evaluate(
                        "(node, theme) => node.dataset.theme = theme", theme
                    )
                    self.assertTrue(
                        page.evaluate(
                            "document.documentElement.scrollWidth <= window.innerWidth + 2"
                        ),
                        f"overflow: {route} {width} {theme}",
                    )
