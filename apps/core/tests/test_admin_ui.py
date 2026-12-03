"""Verify native admin appearance hooks and preserve read-only permissions."""

from datetime import date

from django.contrib import admin
from django.test import RequestFactory, TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.core.admin_ui.display import badge, code_value
from apps.finance.models import CategoryModel, TransactionModel
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


class AdminUiTests(TestCase):
    """Inspect admin pages using synthetic users and transactions only."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_superuser("admin@example.invalid", "test-pass-12345")
        cls.user = UserModel.objects.create_user("user@example.invalid", "test-pass-12345")
        cls.category = save_category(user=cls.user, name="Synthetic", kind="expense")
        cls.transaction = create_transaction(
            user=cls.user, category_id=cls.category.pk, amount=1250000, date=date(2023, 3, 21)
        )

    def test_account_admin_branding_and_no_hash(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("admin:accounts_usermodel_changelist"))
        self.assertContains(response, "css/admin/finance.css")
        self.assertContains(response, "drd-admin-brand")
        self.assertContains(response, "drd-status")
        self.assertNotContains(response, self.owner.password)

    def test_finance_pages_show_signed_amount_and_category_count(self):
        self.client.force_login(self.owner)
        result = self.client.get(reverse("admin:finance_transactionmodel_changelist"))
        self.assertContains(result, "-1,250,000")
        self.assertContains(result, "1402/01/01")
        categories = self.client.get(reverse("admin:finance_categorymodel_changelist"))
        self.assertContains(categories, "Synthetic")
        request = RequestFactory().get("/")
        request.user = self.owner
        queryset = admin.site._registry[CategoryModel].get_queryset(request)
        self.assertEqual(queryset.get(pk=self.category.pk)._transaction_count, 1)

    def test_read_only_permissions_and_post_rejection(self):
        request = RequestFactory().get("/")
        request.user = self.owner
        for model in (UserModel, CategoryModel, TransactionModel):
            model_admin = admin.site._registry[model]
            self.assertTrue(model_admin.has_view_permission(request))
            self.assertFalse(model_admin.has_add_permission(request))
            self.assertFalse(model_admin.has_change_permission(request))
            self.assertFalse(model_admin.has_delete_permission(request))
        self.client.force_login(self.owner)
        url = reverse("admin:finance_transactionmodel_change", args=[self.transaction.pk])
        self.assertEqual(self.client.post(url, {"amount": 1}).status_code, 403)
        self.transaction.refresh_from_db()
        self.assertEqual(self.transaction.amount, -1250000)

    def test_regular_user_cannot_access_admin(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("admin:finance_transactionmodel_changelist"))
        self.assertEqual(response.status_code, 302)

    def test_status_helpers_escape_untrusted_values(self):
        self.assertNotIn("<script>", code_value("<script>"))
        self.assertNotIn("<script>", badge("<script>", 'bad"class'))
