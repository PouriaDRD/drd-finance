"""Explicit real-browser suite; QA dependency only, never discovered in normal tests."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connections
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from apps.accounts.models import UserModel
from apps.finance.models import TransactionModel
from apps.finance.services.category import save_category


class WorkspaceBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        self.password = "Browser-synthetic-strong-932!"
        self.owner = UserModel.objects.create_superuser(
            "browser-owner@example.invalid", self.password, name="Browser fixture"
        )
        self.member = UserModel.objects.create_user("browser-member@example.invalid", self.password)
        self.category = save_category(user=self.owner, name="Browser expense", kind="expense")
        # Start Playwright after ORM fixtures are committed. Close its loop before
        # Django flushes the test database; never disable Django async safety.
        self.playwright = sync_playwright().start()
        self.addCleanup(self.playwright.stop)
        self.browser = self.playwright.chromium.launch(
            executable_path=os.environ["DRD_QA_BROWSER"], headless=True
        )
        self.addCleanup(self.browser.close)
        self.context = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page.set_default_timeout(12000)
        self.errors = []
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)))

    def read_db(self, fn):
        """Use a separate synchronous connection while Playwright's loop runs."""

        def read():
            try:
                return fn()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(read).result(timeout=10)

    def go(self, route, *args):
        response = self.page.goto(
            self.live_server_url + reverse(route, args=args), wait_until="load"
        )
        self.assertIsNotNone(response)
        self.assertEqual(response.status, 200)

    def login(self, user=None):
        self.go("login")
        self.page.locator('input[name="username"]').fill((user or self.owner).email)
        self.page.locator('input[name="password"]').fill(self.password)
        self.page.locator('form.auth-form button[type="submit"]').click()
        self.page.wait_for_url("**/panel/dashboard/")

    def assert_no_overflow(self):
        self.assertTrue(
            self.page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 2")
        )

    def csv(self, pk):
        return {
            "name": "browser-fixture.csv",
            "mimeType": "text/csv",
            "buffer": f"id,date,persian_date,type,category,amount_toman,description\n{pk},2023-03-21,1402/01/01,expense,Browser expense,-1234,synthetic\n".encode(),
        }

    def test_account_and_transfer_responsive_themes(self):
        self.login()
        for route in ("profile", "import_file"):
            self.go(route)
            self.assert_no_overflow()
            self.page.locator("[data-theme-toggle]").click()
            self.assertIn(self.page.locator("html").get_attribute("data-theme"), ("light", "dark"))
            self.assert_no_overflow()
            self.page.set_viewport_size({"width": 390, "height": 844})
            self.assert_no_overflow()
            self.page.set_viewport_size({"width": 1440, "height": 900})
        self.assertEqual(self.errors, [])

    def test_file_selection_validation_clear_and_drop(self):
        self.login()
        self.go("import_file")
        field = self.page.locator('input[type="file"]')
        submit = self.page.locator('button[value="preview"]')
        expect(submit).to_be_disabled()
        field.set_input_files({"name": "bad.txt", "mimeType": "text/plain", "buffer": b"bad"})
        expect(self.page.locator("[data-file-error]")).to_contain_text("CSV")
        expect(submit).to_be_disabled()
        field.set_input_files(
            {"name": "big.csv", "mimeType": "text/csv", "buffer": b"x" * (2 * 1024 * 1024 + 1)}
        )
        expect(submit).to_be_disabled()
        expect(self.page.locator("[data-file-error]")).to_contain_text("MiB")
        field.set_input_files(self.csv(uuid4()))
        expect(submit).to_be_enabled()
        expect(self.page.locator("[data-file-name]")).to_contain_text("browser-fixture.csv")
        self.page.locator("[data-file-clear]").click()
        expect(submit).to_be_disabled()
        self.page.locator("[data-drop-zone]").evaluate("""zone => {
            const data = new DataTransfer();
            data.items.add(new File(['id,data'], 'dropped.csv', {type: 'text/csv'}));
            zone.dispatchEvent(new DragEvent('drop', {bubbles:true, cancelable:true, dataTransfer:data}));
        }""")
        expect(self.page.locator("[data-file-name]")).to_contain_text("dropped.csv")
        expect(submit).to_be_enabled()
        self.page.locator("[data-drop-zone]").evaluate("""zone => {
            const data = new DataTransfer();
            data.items.add(new File(['one'], 'one.csv', {type: 'text/csv'}));
            data.items.add(new File(['two'], 'two.csv', {type: 'text/csv'}));
            zone.dispatchEvent(new DragEvent('drop', {bubbles:true, cancelable:true, dataTransfer:data}));
        }""")
        expect(submit).to_be_disabled()
        expect(self.page.locator("[data-file-error]")).to_contain_text("فقط یک فایل")
        self.assertEqual(field.evaluate("node => node.files.length"), 0)
        self.assertEqual(self.errors, [])

    def test_real_preview_and_apply(self):
        self.login()
        self.go("import_file")
        pk = uuid4()
        self.page.locator('input[type="file"]').set_input_files(self.csv(pk))
        self.page.locator('button[value="preview"]').click()
        expect(self.page.locator('[aria-current="step"]')).to_contain_text("پیش‌نمایش")
        self.assertFalse(self.read_db(lambda: TransactionModel.objects.filter(pk=pk).exists()))
        expect(self.page.locator('button[value="apply"]')).to_be_enabled()
        self.assertEqual(
            self.page.locator('input[type="file"]').evaluate("el => el.files.length"), 1
        )
        self.page.locator('button[value="apply"]').click()
        expect(self.page.locator(".detail-result")).to_contain_text("ثبت موفق")
        self.assertEqual(self.read_db(lambda: TransactionModel.objects.get(pk=pk).amount), -1234)
        expect(self.page.locator('[aria-current="step"]')).to_contain_text("ثبت نهایی")
        self.assertEqual(self.errors, [])

    def test_password_modal_and_no_javascript_fallback(self):
        self.login()
        self.go("profile")
        self.page.locator('a[data-modal][href="' + reverse("password_change") + '"]').click()
        expect(self.page.locator("#action-dialog")).to_be_visible()
        self.page.locator("[data-dialog-close]").click()
        expect(self.page.locator("#action-dialog")).not_to_be_visible()
        cookies = self.context.cookies()
        fallback = self.browser.new_context(java_script_enabled=False)
        self.addCleanup(fallback.close)
        fallback.add_cookies(cookies)
        page = fallback.new_page()
        page.goto(self.live_server_url + reverse("profile"))
        page.locator('a[data-modal][href="' + reverse("password_change") + '"]').click()
        expect(page.locator('input[name="old_password"]')).to_be_visible()
        page.goto(self.live_server_url + reverse("import_file"))
        self.assertFalse(page.locator('button[value="preview"]').is_disabled())

    def test_admin_root_and_operations_mobile(self):
        self.login()
        self.go("admin:index")
        expect(self.page.locator("#admin-operations")).to_be_visible()
        expect(self.page.locator("#recent-actions-module")).to_be_visible()
        expect(self.page.locator("#admin-operations caption")).to_have_text("Operations")
        for width in (1440, 390):
            self.page.set_viewport_size({"width": width, "height": 844})
            self.assert_no_overflow()
        self.page.locator("#admin-operations").get_by_role(
            "link", name="Operations center", exact=True
        ).click()
        expect(self.page.locator("#ops-health")).to_be_visible()
        expect(self.page.locator("#ops-backup")).to_be_visible()
        expect(self.page.locator("#ops-restore")).to_be_visible()
        self.assert_no_overflow()
        self.assertEqual(self.errors, [])

    def test_member_cannot_open_operations(self):
        self.login(self.member)
        self.page.goto(self.live_server_url + reverse("operations:center"))
        self.assertEqual(self.page.url, self.live_server_url + reverse("home"))
        expect(self.page.locator("#ops-backup")).to_have_count(0)
        self.assertEqual(self.errors, [])

    def test_bulk_category_selection_and_confirmation(self):
        self.login()
        self.go("categories")
        form = self.page.locator("[data-bulk-form]")
        expect(form.locator("[data-bulk-submit]")).to_be_disabled()
        form.locator("[data-select-all]").check()
        form.locator('select[name="action"]').select_option("hide")
        expect(form.locator("[data-bulk-submit]")).to_be_enabled()
        form.locator("[data-bulk-submit]").click()
        expect(self.page.locator("main h1")).to_contain_text("تأیید")
        self.assertFalse(
            self.read_db(
                lambda: self.category.__class__.objects.get(pk=self.category.pk).is_archived
            )
        )
        self.page.locator('form.finance-form button[type="submit"]').click()
        expect(self.page.locator(".list-table tbody")).to_contain_text("پنهان")
        self.assertTrue(
            self.read_db(
                lambda: self.category.__class__.objects.get(pk=self.category.pk).is_archived
            )
        )
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.assert_no_overflow()
        self.assertEqual(self.errors, [])

    def test_profile_identity_lines_and_new_file_invalidates_preview(self):
        self.login()
        self.go("profile")
        name = self.page.locator(".identity-name").bounding_box()
        email = self.page.locator(".identity-email").bounding_box()
        self.assertGreaterEqual(email["y"], name["y"] + name["height"] - 1)
        self.go("import_file")
        field = self.page.locator('input[type="file"]')
        field.set_input_files(self.csv(uuid4()))
        self.page.locator('button[value="preview"]').click()
        expect(self.page.locator('button[value="apply"]')).to_be_enabled()
        field.set_input_files(self.csv(uuid4()))
        expect(self.page.locator('button[value="apply"]')).to_have_count(0)
        expect(self.page.locator('input[name="proof"]')).to_have_value("")
        self.assertEqual(self.errors, [])

    def test_transfer_tabs_hash_history_keyboard_and_file_retention(self):
        self.login()
        self.go("import_file")
        expect(self.page.locator("#import")).to_be_visible()
        expect(self.page.locator("#export")).not_to_be_visible()
        file_input = self.page.locator('input[type="file"]')
        file_input.set_input_files(self.csv(uuid4()))
        self.page.locator('[data-transfer-tab="export"]').click()
        expect(self.page.locator("#import")).not_to_be_visible()
        expect(self.page.locator("#export")).to_be_visible()
        expect(self.page.locator('[data-transfer-tab="export"]')).to_have_attribute(
            "aria-selected", "true"
        )
        self.page.go_back()
        expect(self.page.locator("#import")).to_be_visible()
        self.assertEqual(file_input.evaluate("el => el.files.length"), 1)
        self.page.locator('[data-transfer-tab="import"]').focus()
        self.page.keyboard.press("End")
        expect(self.page.locator("#export")).to_be_visible()
        self.page.goto(self.live_server_url + reverse("import_file") + "#export")
        expect(self.page.locator("#export")).to_be_visible()
        self.assertEqual(self.errors, [])

    def test_native_transfer_tabs_without_javascript(self):
        self.login()
        fallback = self.browser.new_context(java_script_enabled=False)
        self.addCleanup(fallback.close)
        fallback.add_cookies(self.context.cookies())
        page = fallback.new_page()
        page.goto(self.live_server_url + reverse("import_file"))
        expect(page.locator("#import")).to_be_visible()
        expect(page.locator("#export")).not_to_be_visible()
        page.locator('[data-transfer-tab="export"]').click()
        expect(page.locator("#export")).to_be_visible()
        expect(page.locator("#import")).not_to_be_visible()
        page.goto(self.live_server_url + reverse("import_file") + "#import")
        expect(page.locator("#import")).to_be_visible()
        expect(page.locator("#export")).not_to_be_visible()

    def test_real_report_chart_colors_details_and_mobile(self):
        from datetime import date
        from apps.finance.services.transaction import create_transaction

        def seed_chart():
            income = save_category(user=self.owner, name="Browser income", kind="income")
            create_transaction(
                user=self.owner, category_id=income.pk, amount=25000, date=date(2023, 3, 21)
            )
            create_transaction(
                user=self.owner, category_id=self.category.pk, amount=12345, date=date(2023, 3, 21)
            )

        self.read_db(seed_chart)
        self.login()
        for url in (
            reverse("dashboard") + "?year=1402",
            reverse("reports") + "?year=1402&month=1",
            reverse("reports") + "?year=1402&period=year",
        ):
            self.page.goto(self.live_server_url + url)
            expect(self.page.locator("svg.report-chart")).to_be_visible()
            income = self.page.locator(".report-chart rect.chart-income")
            expense = self.page.locator(".report-chart rect.chart-expense")
            expect(income).to_have_count(1)
            expect(expense).to_have_count(1)
            self.assertNotEqual(
                income.evaluate("el => getComputedStyle(el).fill"),
                expense.evaluate("el => getComputedStyle(el).fill"),
            )
            self.assertEqual(self.page.locator("meter").count(), 0)
            self.page.locator(".report-data summary").click()
            expect(self.page.locator(".report-data table")).to_be_visible()
            for width in (1440, 390):
                self.page.set_viewport_size({"width": width, "height": 844})
                self.assert_no_overflow()
            self.page.locator("[data-theme-toggle]").click()
            self.assert_no_overflow()
        self.assertEqual(self.errors, [])

    def test_delete_modal_cancel_and_permanent_delete(self):
        from datetime import date
        from apps.finance.services.transaction import create_transaction

        pk = self.read_db(
            lambda: create_transaction(
                user=self.owner,
                category_id=self.category.pk,
                amount=12345,
                date=date(2023, 3, 21),
                description="Delete fixture",
            ).pk
        )
        self.login()
        url = self.live_server_url + reverse("transactions") + "?year=1402&month=1"
        self.page.goto(url)
        link = self.page.locator(
            'a[data-modal][href="' + reverse("transaction_delete", args=[pk]) + '"]'
        )
        link.click()
        dialog = self.page.locator("#action-dialog")
        expect(dialog).to_be_visible()
        expect(dialog.locator(".delete-facts")).to_contain_text("Delete fixture")
        expect(dialog.locator("[data-dialog-cancel]")).to_be_focused()
        dialog.locator("[data-dialog-cancel]").click()
        expect(dialog).not_to_be_visible()
        self.assertEqual(self.page.url, url)
        self.assertTrue(self.read_db(lambda: TransactionModel.objects.filter(pk=pk).exists()))
        link.click()
        dialog.locator('button[type="submit"]').click()
        self.page.wait_for_url(url)
        expect(link).to_have_count(0)
        self.assertFalse(self.read_db(lambda: TransactionModel.objects.filter(pk=pk).exists()))
        self.assertEqual(self.errors, [])

    def test_preview_picker_hidden_top_actions_and_replace(self):
        self.login()
        self.go("import_file")
        field = self.page.locator('input[type="file"]')
        field.set_input_files(self.csv(uuid4()))
        self.page.locator('button[value="preview"]').click()
        expect(self.page.locator('[data-preview-ready="true"]')).to_be_visible()
        expect(self.page.locator("[data-drop-zone]")).not_to_be_visible()
        expect(self.page.locator("[data-file-replace]")).to_be_visible()
        apply = self.page.locator('button[value="apply"]')
        expect(apply).to_be_enabled()
        self.assertLess(
            apply.bounding_box()["y"], self.page.locator(".preview-scroll").bounding_box()["y"]
        )
        self.assertEqual(field.evaluate("el => el.files.length"), 1)
        with self.page.expect_file_chooser() as chooser:
            self.page.locator("[data-file-replace]").click()
        chooser.value.set_files(self.csv(uuid4()))
        expect(self.page.locator("[data-drop-zone]")).to_be_visible()
        expect(apply).to_have_count(0)
        expect(self.page.locator('input[name="proof"]')).to_have_value("")
        self.assertEqual(self.errors, [])

    def test_profile_alignment_and_current_month_mobile(self):
        self.login()
        for width in (1440, 390):
            self.page.set_viewport_size({"width": width, "height": 844})
            self.go("profile")
            for selector in (".identity-name", ".identity-email", ".identity-caption"):
                self.assertEqual(
                    self.page.locator(selector).evaluate("el => getComputedStyle(el).textAlign"),
                    "right",
                )
            self.assert_no_overflow()
            self.go("dashboard")
            expect(self.page.locator("[data-dashboard-today]")).to_be_visible()
            expect(self.page.locator('[data-summary-scope="current-month"]')).to_be_visible()
            self.assert_no_overflow()
        self.assertEqual(self.errors, [])

    def test_compact_ledger_horizontal_actions_and_mobile(self):
        from datetime import date
        from apps.finance.services.transaction import create_transaction

        self.read_db(
            lambda: create_transaction(
                user=self.owner,
                category_id=self.category.pk,
                amount=12345,
                date=date(2023, 3, 21),
                description="Long synthetic ledger description " * 5,
            )
        )
        self.login()
        self.page.goto(self.live_server_url + reverse("transactions") + "?year=1402&month=1")
        row = self.page.locator(".ledger-row").first
        expect(row).to_be_visible()
        actions = row.locator(".ledger-icon-action")
        expect(actions).to_have_count(2)
        for width in (1440, 390):
            self.page.set_viewport_size({"width": width, "height": 844})
            self.assert_no_overflow()
            self.assertLessEqual(
                abs(actions.nth(0).bounding_box()["y"] - actions.nth(1).bounding_box()["y"]), 2
            )
            if width == 390:
                region = self.page.locator(".ledger-table")
                self.assertTrue(region.evaluate("el => el.scrollWidth > el.clientWidth"))
                self.assertEqual(
                    row.locator(".amount-cell").evaluate("el => getComputedStyle(el).textAlign"),
                    "center",
                )
            expect(row.locator(".amount-cell")).not_to_contain_text("تومان")
            row.locator('input[name="ids"]').check()
            expect(row).to_have_class("ledger-row is-selected")
            row.locator('input[name="ids"]').uncheck()
            self.page.locator("[data-theme-toggle]").click()
            self.assert_no_overflow()
        self.assertEqual(self.errors, [])

    def test_mobile_bottom_navigation_more_and_member_permissions(self):
        self.login(self.member)
        self.page.set_viewport_size({"width": 390, "height": 844})
        expect(self.page.locator("#panel-sidebar")).not_to_be_visible()
        nav = self.page.locator("[data-mobile-nav]")
        expect(nav).to_be_visible()
        visible = nav.locator(":scope > a:visible, :scope > button:visible")
        expect(visible).to_have_count(5)
        self.assertGreater(visible.nth(0).bounding_box()["x"], visible.nth(4).bounding_box()["x"])
        self.assertEqual(nav.evaluate("el => getComputedStyle(el).position"), "fixed")
        self.page.locator("[data-mobile-more-open]").click()
        dialog = self.page.locator("#mobile-more-dialog")
        expect(dialog).to_be_visible()
        expect(dialog.locator('a[href="' + reverse("admin:index") + '"]')).to_have_count(0)
        expect(dialog.locator('a[href="' + reverse("profile") + '"]')).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(dialog).not_to_be_visible()
        expect(self.page.locator("[data-mobile-more-open]")).to_be_focused()
        self.page.locator("[data-mobile-more-open]").click()
        dialog.locator("[data-logout-open]").click()
        expect(dialog).not_to_be_visible()
        expect(self.page.locator("#logout-dialog")).to_be_visible()
        self.page.locator("[data-logout-close]").click()
        expect(self.page.locator("#logout-dialog")).not_to_be_visible()
        self.assert_no_overflow()
        self.assertEqual(self.errors, [])

    def test_sidebar_motion_and_mobile_scroll_regions(self):
        self.login()
        self.go("categories")
        for i in range(20):
            self.read_db(
                lambda i=i: save_category(
                    user=self.owner, name=f"Scroll fixture {i}", kind="expense"
                )
            )
        self.go("categories")
        # Locator assertions retry without evaluating strings as JavaScript under CSP.
        expect(self.page.locator("body.sidebar-motion-ready")).to_have_count(1)
        sidebar = self.page.locator("#panel-sidebar")
        toggle = self.page.locator("[data-sidebar-toggle]")
        self.assertNotEqual(sidebar.evaluate("el => getComputedStyle(el).transitionDuration"), "0s")
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(sidebar).to_have_css("width", "65px")
        self.assertLessEqual(sidebar.bounding_box()["width"], 70)
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "true")
        expect(sidebar).to_have_css("width", "246px")
        self.assertGreaterEqual(sidebar.bounding_box()["width"], 240)
        region = self.page.locator(".list-table")
        self.assertTrue(region.evaluate("el => el.scrollHeight > el.clientHeight"))
        region.evaluate("el => el.scrollTop = 100")
        self.assertGreater(region.evaluate("el => el.scrollTop"), 0)
        self.page.set_viewport_size({"width": 390, "height": 844})
        expect(sidebar).not_to_be_visible()
        self.assert_no_overflow()
        self.assertEqual(self.errors, [])

    def test_brand_landing_and_theme_mobile_desktop(self):
        self.go("home")
        expect(self.page.locator("#landing-title")).to_be_visible()
        expect(self.page.locator(".brand-demo")).to_contain_text("داده نمونه")
        for width in (1440, 390):
            self.page.set_viewport_size({"width": width, "height": 844})
            for _ in range(2):
                self.page.locator("[data-theme-toggle]").click()
                self.assertEqual(
                    self.page.locator("html").evaluate(
                        "el => getComputedStyle(el).getPropertyValue('--primary').trim()"
                    ),
                    "#08734f",
                )
                self.assert_no_overflow()
        self.assertEqual(self.errors, [])

    def test_mobile_more_exit_motion_and_reduced_motion(self):
        self.login()
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.emulate_media(reduced_motion="no-preference")
        trigger = self.page.locator("[data-mobile-more-open]")
        dialog = self.page.locator("#mobile-more-dialog")
        dialog.evaluate(
            "el => el.addEventListener('animationstart', e => {"
            "if (e.animationName === 'mobile-sheet-out' && !e.pseudoElement) "
            "el.dataset.exitRan = 'yes'; })"
        )
        for method in ("button", "escape", "backdrop", "logout"):
            dialog.evaluate("el => delete el.dataset.exitRan")
            trigger.click()
            expect(dialog).to_be_visible()
            expect(dialog).to_have_css("transform", "matrix(1, 0, 0, 1, 0, 0)")
            if method == "button":
                dialog.locator("[data-mobile-more-close]").click()
            elif method == "escape":
                self.page.keyboard.press("Escape")
            elif method == "backdrop":
                self.page.mouse.click(10, 10)
            else:
                dialog.locator("[data-logout-open]").click()
            expect(dialog).not_to_be_visible()
            expect(dialog).to_have_attribute("data-exit-ran", "yes")
            if method == "logout":
                confirmation = self.page.locator("#logout-dialog")
                expect(confirmation).to_be_visible()
                confirmation.locator("[data-logout-close]").click()
                expect(confirmation).not_to_be_visible()
            expect(trigger).to_have_attribute("aria-expanded", "false")
            expect(trigger).to_be_focused()
        self.page.emulate_media(reduced_motion="reduce")
        trigger.click()
        expect(dialog).to_have_css("animation-name", "none")
        self.page.keyboard.press("Escape")
        expect(dialog).not_to_be_visible()
        trigger.click()
        self.page.set_viewport_size({"width": 1440, "height": 900})
        expect(dialog).not_to_be_visible()
        self.assertEqual(self.errors, [])

    def test_neutral_dark_palette_and_richer_public_landing(self):
        self.page.emulate_media(color_scheme="dark")
        self.go("home")
        html = self.page.locator("html")
        expect(html).to_have_css("color-scheme", "dark")
        self.assertEqual(
            html.evaluate("el => getComputedStyle(el).getPropertyValue('--bg').trim()"),
            "#111418",
        )
        expect(self.page.locator(".brand-highlights article")).to_have_count(3)
        expect(self.page.locator(".brand-spending progress")).to_have_count(4)
        question = self.page.locator(".brand-faq details").first
        question.locator("summary").click()
        expect(question.locator("p")).to_be_visible()
        for width in (1440, 768, 390, 320):
            self.page.set_viewport_size({"width": width, "height": 844})
            self.assert_no_overflow()
        self.page.locator("[data-theme-toggle]").click()
        expect(html).to_have_css("color-scheme", "light")
        self.assert_no_overflow()
        self.assertEqual(self.errors, [])

    def test_p00_public_navigation_and_downloads(self):
        for route in ("home", "guide", "downloads"):
            self.go(route)
            active = self.page.locator('.public-nav a[aria-current="page"]')
            expect(active).to_have_count(1)
            expect(active).to_have_attribute("href", reverse(route))
            expect(self.page.locator("[data-site-footer]")).to_be_visible()
            for width in (1440, 390, 320):
                self.page.set_viewport_size({"width": width, "height": 844})
                self.assert_no_overflow()
                expect(active).to_be_visible()
            self.page.set_viewport_size({"width": 1440, "height": 900})
        expect(self.page.locator(".download-platform-grid article")).to_have_count(4)
        self.assertEqual(self.errors, [])

    def test_p00_report_scroll_and_amount_alignment(self):
        from datetime import date
        from apps.finance.services.transaction import create_transaction

        def seed():
            for i in range(12):
                cat = save_category(user=self.owner, name=f"Report fixture {i}", kind="expense")
                create_transaction(
                    user=self.owner, category_id=cat.pk, amount=1000 + i, date=date(2023, 3, 21)
                )

        self.read_db(seed)
        self.login()
        self.page.goto(self.live_server_url + reverse("reports") + "?year=1402&month=1")
        region = self.page.locator('[data-category-kind="expense"] .category-report-table')
        expect(region).to_be_visible()
        self.assertTrue(region.evaluate("el => el.scrollHeight > el.clientHeight"))
        for width in (1440, 390):
            self.page.set_viewport_size({"width": width, "height": 844})
            self.assert_no_overflow()
            if width == 390:
                self.assertTrue(region.evaluate("el => el.scrollWidth > el.clientWidth"))
            for selector in ("th.money-column", "td.money-column", "td.count-column"):
                self.assertEqual(
                    region.locator(selector).first.evaluate("el => getComputedStyle(el).textAlign"),
                    "center",
                )
            expect(region.locator("td.money-column").first).not_to_contain_text("تومان")
        self.assertEqual(self.errors, [])

    def test_native_admin_palette_light_dark_auto(self):
        self.login()
        for route in (
            "admin:index",
            "admin:finance_categorymodel_changelist",
            "operations:center",
            "operations:logs",
        ):
            self.go(route)
            html = self.page.locator("html")
            for theme, scheme in (
                ("light", "light"),
                ("dark", "dark"),
                ("auto", "light"),
                ("auto", "dark"),
            ):
                with self.subTest(route=route, theme=theme, scheme=scheme):
                    self.page.emulate_media(color_scheme=scheme)
                    result = html.evaluate(
                        """(el, theme) => {
                          el.dataset.theme = theme;
                          const vars = ['--primary','--secondary','--accent','--header-bg',
                            '--header-color','--header-branding-color','--link-fg',
                            '--link-hover-color','--link-selected-fg','--selected-row',
                            '--button-bg','--button-hover-bg','--default-button-bg',
                            '--default-button-hover-bg','--body-bg','--body-fg'];
                          const snapshot = () => {
                            const style = getComputedStyle(el);
                            const header = document.querySelector('#header');
                            const caption = document.querySelector('.module caption');
                            return [vars.map(v => style.getPropertyValue(v).trim()),
                              getComputedStyle(header).backgroundColor,
                              getComputedStyle(header).color,
                              caption ? getComputedStyle(caption).backgroundColor : null];
                          };
                          const custom = [...document.styleSheets].filter(sheet => sheet.href &&
                            new URL(sheet.href).pathname.includes('/static/css/'));
                          const enabled = custom.filter(sheet => !sheet.disabled);
                          const actual = snapshot();
                          let native;
                          try { enabled.forEach(sheet => sheet.disabled = true); native = snapshot(); }
                          finally { enabled.forEach(sheet => sheet.disabled = false); }
                          return {actual, native, count: enabled.length};
                        }""",
                        theme,
                    )
                    self.assertGreater(result["count"], 0)
                    self.assertEqual(result["actual"], result["native"])
            expect(self.page.locator(".drd-admin-brand")).to_be_visible()
        self.assertEqual(self.errors, [])

    def test_transaction_create_pending_modal_and_duplicate_submit(self):
        self.login()
        self.go("transactions")
        self.page.locator('a[data-modal][href="' + reverse("transaction_new") + '"]').click()
        form = self.page.locator("#action-dialog form[data-transaction-create]")
        button = form.locator('button[type="submit"]')
        expect(button).to_be_enabled()
        button.click()
        expect(button).to_be_enabled()  # Empty required fields must not lock the form.
        form.locator('select[name="category"]').select_option(str(self.category.pk))
        form.locator('input[name="amount"]').fill("1234")
        form.locator('textarea[name="description"]').fill("pending guard fixture")
        seen = []

        def observe(route):
            if route.request.method != "POST":
                route.continue_()
                return
            seen.append(
                self.page.evaluate(
                    """() => {
                    const f = document.querySelector('#action-dialog form[data-transaction-create]');
                    const b = f.querySelector('button[type=submit]');
                    const result = [b.disabled, b.textContent.trim(), f.getAttribute('aria-busy')];
                    f.requestSubmit();
                    b.click();
                    return result;
                }"""
                )
            )
            route.continue_()

        self.page.route("**" + reverse("transaction_new"), observe)
        button.click()
        self.page.wait_for_url("**/transactions/?year=*&month=*")
        self.assertEqual(seen, [[True, "در حال ثبت تراکنش", "true"]])
        self.assertEqual(
            self.read_db(lambda: TransactionModel.objects.filter(user=self.owner).count()), 1
        )
        self.assertEqual(self.errors, [])

    def test_transaction_create_native_pending_and_validation_retry(self):
        self.login()
        self.go("transaction_new")
        form = self.page.locator("main form[data-transaction-create]")
        button = form.locator('button[type="submit"]')
        button.click()
        expect(button).to_be_enabled()
        form.locator('select[name="category"]').select_option(str(self.category.pk))
        form.locator('input[name="amount"]').fill("1234")
        self.page.evaluate(
            """() => {
                window.addEventListener('submit', (event) => event.preventDefault(), {once: true});
                document.querySelector('form[data-transaction-create]').requestSubmit();
            }"""
        )
        expect(button).to_be_disabled()
        expect(button).to_contain_text("در حال ثبت تراکنش")
        self.assertTrue(
            form.evaluate(
                """f => !f.dispatchEvent(new Event('submit', {bubbles: true, cancelable: true}))"""
            )
        )
        self.page.evaluate(
            "window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))"
        )
        expect(button).to_be_enabled()
        expect(button).to_have_text("ثبت تراکنش")
        button.click()
        self.page.wait_for_url("**/transactions/?year=*&month=*")
        self.assertEqual(
            self.read_db(lambda: TransactionModel.objects.filter(user=self.owner).count()), 1
        )
        self.assertEqual(self.errors, [])

    def test_transaction_create_modal_unknown_outcome_keeps_button_locked(self):
        self.login()
        self.go("transactions")
        self.page.locator('a[data-modal][href="' + reverse("transaction_new") + '"]').click()
        form = self.page.locator("#action-dialog form[data-transaction-create]")
        form.locator('select[name="category"]').select_option(str(self.category.pk))
        form.locator('input[name="amount"]').fill("1234")
        self.page.route("**" + reverse("transaction_new"), lambda route: route.abort())
        button = form.locator('button[type="submit"]')
        button.click()
        expect(form.locator('[role="alert"]')).to_contain_text("نتیجه عملیات تأیید نشد")
        expect(button).to_be_disabled()
        expect(button).to_have_text("نتیجه ثبت نامشخص است")
        self.assertEqual(
            self.read_db(lambda: TransactionModel.objects.filter(user=self.owner).count()), 0
        )
        self.assertEqual(self.errors, [])

    def test_rc2_header_geometry_and_minimal_active_state(self):
        for route in ("home", "guide", "downloads"):
            self.go(route)
            for width in (320, 390, 760, 1440):
                self.page.set_viewport_size({"width": width, "height": 844})
                for theme in ("light", "dark"):
                    self.page.locator("html").evaluate(
                        "(el, theme) => el.dataset.theme = theme", theme
                    )
                    self.assert_no_overflow()
                    header = self.page.locator("[data-site-header]")
                    self.assertTrue(
                        header.evaluate("""el => {
                        const box = el.getBoundingClientRect();
                        const nav = el.querySelector('.public-nav');
                        const link = nav.querySelector('[aria-current=page]');
                        const style = getComputedStyle(link);
                        return [...nav.children].every(a => {
                            const b = a.getBoundingClientRect();
                            return b.top >= box.top && b.bottom <= box.bottom + 1 && b.left >= box.left && b.right <= box.right;
                        }) && style.backgroundColor === 'rgba(0, 0, 0, 0)' && parseFloat(style.borderBottomWidth) === 0;
                    }""")
                    )
                    self.assertTrue(
                        header.evaluate(
                            "el => el.getBoundingClientRect().bottom <= document.querySelector('main').getBoundingClientRect().top + 1"
                        )
                    )
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.login()
        self.assert_no_overflow()
        expect(self.page.locator("[data-site-header] .public-nav")).to_have_count(0)
        self.assertEqual(self.errors, [])
