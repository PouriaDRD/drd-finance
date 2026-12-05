"""Brand shell, mobile permission boundaries and pagination regressions."""

from datetime import date
from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


class BrandNavigationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = UserModel.objects.create_user(
            "brand-member@example.invalid", "Synthetic-brand-932!"
        )
        cls.admin = UserModel.objects.create_superuser(
            "brand-admin@example.invalid", "Synthetic-brand-932!"
        )

    def test_public_header_has_no_dashboard_link(self):
        self.client.force_login(self.member)
        for name in ("home", "guide", "downloads"):
            response = self.client.get(reverse(name))
            header = (
                response.content.decode().split("data-site-header>", 1)[1].split("</header>", 1)[0]
            )
            self.assertNotIn(reverse("dashboard"), header)
            self.assertNotContains(response, "data-mobile-nav")
            self.assertNotContains(response, 'id="panel-sidebar"')

    def test_private_header_has_only_brand_and_controls(self):
        self.client.force_login(self.member)
        response = self.client.get(reverse("dashboard"))
        header = response.content.decode().split("data-site-header>", 1)[1].split("</header>", 1)[0]
        self.assertNotIn('class="header-home"', header)
        self.assertNotIn("پنل کاربری", header)
        self.assertNotIn("صفحه اصلی", header)
        self.assertNotIn("public-nav", header)
        self.assertIn("header-brand", header)
        self.assertIn("data-sidebar-toggle", header)
        self.assertNotIn(reverse("profile"), header)

    def test_mobile_links_and_permissions(self):
        self.client.force_login(self.member)
        page = self.client.get(reverse("dashboard"))
        nav = page.content.decode().split("data-mobile-nav>", 1)[1].split("</nav>", 1)[0]
        paths = [reverse(name) for name in ("dashboard", "transactions", "categories", "reports")]
        self.assertEqual(
            [nav.index(path) for path in paths], sorted(nav.index(path) for path in paths)
        )
        self.assertContains(page, 'id="mobile-more-dialog"')
        self.assertContains(page, "data-mobile-more-open")
        self.assertNotContains(page, reverse("admin:index"))
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("dashboard")), reverse("admin:index"))

    def test_logout_actions_exist_and_remain_post(self):
        self.client.force_login(self.member)
        for route in ("dashboard", "profile"):
            page = self.client.get(reverse(route))
            self.assertContains(page, "workspace-logout-form")
            self.assertContains(page, 'id="logout-dialog"')
            self.assertContains(page, "csrfmiddlewaretoken")
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)

    @override_settings(DEBUG=False)
    def test_public_seo_and_private_noindex(self):
        page = self.client.get(reverse("home"), {"tracking": "synthetic"})
        self.assertContains(page, 'rel="canonical"')
        self.assertContains(page, 'property="og:image:alt"')
        self.assertContains(page, 'name="twitter:image:alt"')
        self.assertContains(page, settings.APP_CONFIG.public_origin + reverse("home"))
        self.assertNotContains(page, "tracking=synthetic")
        self.assertContains(page, "داده نمونه")
        self.client.force_login(self.member)
        private = self.client.get(reverse("dashboard"))
        self.assertIn("noindex", private["X-Robots-Tag"])
        self.assertNotContains(private, 'rel="canonical"')

    def test_pagination_preserves_period_and_search(self):
        self.client.force_login(self.member)
        category = save_category(user=self.member, name="Synthetic category", kind="expense")
        for _ in range(31):
            create_transaction(
                user=self.member,
                category_id=category.pk,
                amount=123,
                date=date(2023, 3, 21),
                description="matched fixture",
            )
        response = self.client.get(
            reverse("transactions"), {"year": 1402, "month": 1, "q": "matched"}
        )
        self.assertEqual(response.context["rows"].paginator.count, 31)
        self.assertContains(response, "pagination-refined")
        self.assertContains(response, 'rel="next"')
        self.assertContains(response, "page=2")
        self.assertContains(response, "year=1402")
        self.assertContains(response, "q=matched")
        self.assertContains(response, 'aria-current="page"')
        second = self.client.get(
            reverse("transactions"), {"year": 1402, "month": 1, "q": "matched", "page": 2}
        )
        self.assertEqual(second.context["rows"].number, 2)
        self.assertContains(second, 'rel="prev"')
        self.assertNotContains(second, 'rel="next"')

    def test_scrollable_regions_are_keyboard_focusable(self):
        self.client.force_login(self.member)
        for route, label in (
            ("categories", "همه دسته‌بندی‌ها"),
            ("profile", "تاریخچه ورود"),
            ("transactions", "دفتر گردش حساب"),
        ):
            page = self.client.get(reverse(route))
            self.assertContains(page, f'tabindex="0" role="region" aria-label="{label}"')
