"""Bulk operations, authorization, confirmation, and uncategorized regressions."""

from datetime import date
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.finance.models import CategoryModel, TransactionModel
from apps.finance.selectors.reporting import period_summary
from apps.finance.services.bulk import confirmation, execute
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction, update_transaction


class BulkWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user(
            "bulk-owner@example.invalid", "Synthetic-bulk-932!"
        )
        cls.other = UserModel.objects.create_user(
            "bulk-other@example.invalid", "Synthetic-bulk-932!"
        )
        cls.admin = UserModel.objects.create_superuser(
            "bulk-admin@example.invalid", "Synthetic-bulk-932!"
        )
        cls.staff = UserModel.objects.create_user(
            "bulk-staff@example.invalid", "Synthetic-bulk-932!", role="admin"
        )
        cls.a = save_category(user=cls.owner, name="Bulk income", kind="income")
        cls.b = save_category(user=cls.owner, name="Bulk expense", kind="expense")
        cls.foreign = save_category(user=cls.other, name="Foreign bulk", kind="expense")
        cls.t1 = create_transaction(
            user=cls.owner, category_id=cls.a.pk, amount=100, date=date(2023, 3, 21)
        )
        cls.t2 = create_transaction(
            user=cls.owner, category_id=cls.b.pk, amount=40, date=date(2023, 3, 21)
        )
        cls.t3 = create_transaction(
            user=cls.other, category_id=cls.foreign.pk, amount=99, date=date(2023, 3, 21)
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def run_bulk(self, resource, action, ids, actor=None, administrator=False):
        actor = actor or self.owner
        proof = confirmation(actor, resource, action, ids, administrator=administrator)
        return execute(actor, resource, action, ids, proof, administrator=administrator)

    def test_hide_and_activate_preserve_transactions(self):
        ids = [self.a.pk, self.b.pk]
        self.assertEqual(self.run_bulk("categories", "hide", ids), 2)
        self.assertEqual(CategoryModel.objects.filter(user=self.owner, is_archived=True).count(), 2)
        self.assertEqual(TransactionModel.objects.filter(user=self.owner).count(), 2)
        self.assertEqual(self.run_bulk("categories", "activate", ids), 2)
        self.assertFalse(CategoryModel.objects.filter(user=self.owner, is_archived=True).exists())

    def test_hidden_not_selectable_for_new_but_existing_editable(self):
        self.run_bulk("categories", "hide", [self.a.pk])
        response = self.client.get(reverse("transaction_new"))
        self.assertNotContains(response, str(self.a.pk))
        self.assertContains(
            self.client.get(reverse("transaction_edit", args=[self.t1.pk])), str(self.a.pk)
        )
        self.assertEqual(
            self.client.post(
                reverse("transaction_new"),
                {"category": self.a.pk, "amount": "10", "date": "1402/01/01"},
            ).status_code,
            200,
        )
        self.assertEqual(TransactionModel.objects.filter(user=self.owner).count(), 2)

    def test_delete_categories_preserves_ids_amount_direction_and_total(self):
        before = period_summary(self.owner, year=1402, month=1)
        self.assertEqual(self.run_bulk("categories", "delete", [self.a.pk, self.b.pk]), 2)
        for row, amount, kind in ((self.t1, 100, "income"), (self.t2, -40, "expense")):
            row.refresh_from_db()
            self.assertIsNone(row.category_id)
            self.assertEqual((row.amount, row.type, row.date), (amount, kind, date(2023, 3, 21)))
        self.assertEqual(period_summary(self.owner, year=1402, month=1), before)
        self.assertTrue(CategoryModel.objects.filter(pk=self.foreign.pk).exists())
        self.assertTrue(TransactionModel.objects.filter(pk=self.t3.pk).exists())

    def test_uncategorized_display_reports_and_edit(self):
        self.run_bulk("categories", "delete", [self.b.pk])
        for route in ("transactions", "reports"):
            self.assertContains(
                self.client.get(reverse(route), {"year": 1402, "month": 1}), "فاقد دسته‌بندی"
            )
        response = self.client.post(
            reverse("transaction_edit", args=[self.t2.pk]),
            {"category": "", "amount": "55", "date": "1402/01/01", "description": "Changed"},
        )
        self.assertEqual(response.status_code, 302)
        self.t2.refresh_from_db()
        self.assertEqual(
            (self.t2.amount, self.t2.type, self.t2.category_id), (-55, "expense", None)
        )

    def test_uncategorized_reassignment(self):
        self.run_bulk("categories", "delete", [self.b.pk])
        update_transaction(
            user=self.owner,
            transaction_id=self.t2.pk,
            category_id=self.a.pk,
            amount=55,
            date=date(2023, 3, 21),
        )
        self.t2.refresh_from_db()
        self.assertEqual(
            (self.t2.amount, self.t2.type, self.t2.category_id), (55, "income", self.a.pk)
        )

    def test_categorized_cannot_silently_clear_category(self):
        with self.assertRaises(ValidationError):
            update_transaction(
                user=self.owner,
                transaction_id=self.t1.pk,
                category_id=None,
                amount=1,
                date=date(2023, 3, 21),
            )
        self.t1.refresh_from_db()
        self.assertEqual(self.t1.category_id, self.a.pk)

    def test_bulk_delete_transactions_preserves_categories(self):
        self.assertEqual(self.run_bulk("transactions", "delete", [self.t1.pk, self.t2.pk]), 2)
        self.assertFalse(TransactionModel.objects.filter(user=self.owner).exists())
        self.assertEqual(CategoryModel.objects.filter(user=self.owner).count(), 2)
        self.assertTrue(TransactionModel.objects.filter(pk=self.t3.pk).exists())

    def test_mixed_owner_selection_atomic(self):
        for resource, ids in (
            ("categories", [self.a.pk, self.foreign.pk]),
            ("transactions", [self.t1.pk, self.t3.pk]),
        ):
            with self.subTest(resource=resource), self.assertRaises(ValidationError):
                confirmation(self.owner, resource, "delete", ids)
        self.assertEqual(CategoryModel.objects.count(), 3)
        self.assertEqual(TransactionModel.objects.count(), 3)

    def test_invalid_missing_duplicate_oversized_and_empty_selection(self):
        for ids in (
            [],
            ["not-a-uuid"],
            [uuid4()],
            [self.a.pk, self.a.pk],
            [uuid4() for _ in range(101)],
        ):
            with self.subTest(ids=len(ids)), self.assertRaises(ValidationError):
                confirmation(self.owner, "categories", "delete", ids)
        self.assertEqual(CategoryModel.objects.count(), 3)

    def test_invalid_action_and_transaction_hide_rejected(self):
        for resource, action in (
            ("categories", "anything"),
            ("transactions", "hide"),
            ("other", "delete"),
        ):
            with self.subTest(resource=resource, action=action), self.assertRaises(ValidationError):
                confirmation(self.owner, resource, action, [self.a.pk])

    def test_confirmation_tampering_action_actor_and_selection(self):
        proof = confirmation(self.owner, "categories", "hide", [self.a.pk])
        for actor, action, ids, value in (
            (self.owner, "delete", [self.a.pk], proof),
            (self.owner, "hide", [self.b.pk], proof),
            (self.owner, "hide", [self.a.pk], "invalid"),
            (self.admin, "hide", [self.a.pk], proof),
        ):
            with self.subTest(actor=actor, action=action), self.assertRaises(ValidationError):
                execute(actor, "categories", action, ids, value, administrator=actor == self.admin)
        self.assertFalse(CategoryModel.objects.filter(is_archived=True).exists())

    def test_confirmation_expired(self):
        with patch("django.core.signing.time.time", return_value=1000):
            proof = confirmation(self.owner, "categories", "delete", [self.a.pk])
        with (
            patch("django.core.signing.time.time", return_value=1301),
            self.assertRaises(ValidationError),
        ):
            execute(self.owner, "categories", "delete", [self.a.pk], proof)
        self.assertTrue(CategoryModel.objects.filter(pk=self.a.pk).exists())

    def test_deleted_selection_invalidates_confirmation(self):
        proof = confirmation(self.owner, "categories", "hide", [self.a.pk, self.b.pk])
        self.b.delete()
        with self.assertRaises(ValidationError):
            execute(self.owner, "categories", "hide", [self.a.pk, self.b.pk], proof)
        self.a.refresh_from_db()
        self.assertFalse(self.a.is_archived)

    def test_staff_and_regular_cannot_execute_admin_service(self):
        for user in (self.staff, self.owner):
            with self.subTest(user=user), self.assertRaises(PermissionDenied):
                confirmation(user, "categories", "delete", [self.foreign.pk], administrator=True)

    def test_superuser_can_bulk_across_owners_but_panel_is_owner_scoped(self):
        self.assertEqual(
            self.run_bulk("categories", "hide", [self.a.pk, self.foreign.pk], self.admin, True), 2
        )
        with self.assertRaises(ValidationError):
            confirmation(self.admin, "categories", "activate", [self.a.pk])

    def test_panel_post_confirmation_and_no_mutation_before_confirm(self):
        url = reverse("category_bulk")
        ids = [str(self.a.pk), str(self.b.pk)]
        response = self.client.post(url, {"action": "delete", "ids": ids})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "تراکنش‌های مرتبط حذف نمی‌شوند")
        self.assertEqual(CategoryModel.objects.count(), 3)
        response = self.client.post(
            url, {"action": "delete", "ids": ids, "proof": response.context["proof"]}
        )
        self.assertRedirects(response, reverse("categories"))
        self.assertEqual(CategoryModel.objects.count(), 1)
        self.assertEqual(TransactionModel.objects.count(), 3)

    def test_bulk_post_only_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        for route in ("category_bulk", "transaction_bulk"):
            url = reverse(route)
            self.assertEqual(client.get(url).status_code, 405)
            self.assertEqual(
                client.post(url, {"action": "delete", "ids": [self.a.pk]}).status_code, 403
            )
        self.assertEqual(CategoryModel.objects.count(), 3)

    def test_panel_owner_selection_markup(self):
        for route, own, foreign in (
            ("categories", self.a, self.foreign),
            ("transactions", self.t1, self.t3),
        ):
            response = self.client.get(reverse(route), {"year": 1402, "month": 1})
            self.assertContains(response, "data-select-all")
            self.assertContains(response, f'value="{own.pk}"')
            self.assertNotContains(response, str(foreign.pk))

    def test_admin_native_action_confirmation(self):
        self.client.force_login(self.admin)
        url = reverse("admin:finance_categorymodel_changelist")
        self.assertContains(self.client.get(url), "delete_categories")
        ids = [str(self.a.pk), str(self.foreign.pk)]
        data = {
            "action": "delete_categories",
            "_selected_action": ids,
            "select_across": "0",
            "index": "0",
        }
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(CategoryModel.objects.count(), 3)
        data.pop("index")
        data["bulk_proof"] = response.context_data["proof"]
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(CategoryModel.objects.count(), 1)
        self.assertEqual(TransactionModel.objects.count(), 3)

    def test_admin_transaction_delete_confirmation(self):
        self.client.force_login(self.admin)
        url = reverse("admin:finance_transactionmodel_changelist")
        data = {
            "action": "delete_transactions",
            "_selected_action": [str(self.t1.pk)],
            "select_across": "0",
            "index": "0",
        }
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(TransactionModel.objects.filter(pk=self.t1.pk).exists())
        data.pop("index")
        data["bulk_proof"] = response.context_data["proof"]
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(TransactionModel.objects.filter(pk=self.t1.pk).exists())

    def test_admin_select_across_rejected(self):
        self.client.force_login(self.admin)
        url = reverse("admin:finance_categorymodel_changelist")
        self.client.post(
            url,
            {
                "action": "delete_categories",
                "_selected_action": [self.a.pk],
                "select_across": "1",
                "index": "0",
            },
        )
        self.assertEqual(CategoryModel.objects.count(), 3)

    def test_admin_staff_cannot_forge_bulk_with_view_permission(self):
        from django.contrib.auth.models import Permission

        self.staff.user_permissions.add(Permission.objects.get(codename="view_categorymodel"))
        self.client.force_login(self.staff)
        url = reverse("admin:finance_categorymodel_changelist")
        self.assertNotContains(self.client.get(url), "delete_categories")
        self.client.post(
            url,
            {
                "action": "delete_categories",
                "_selected_action": [self.a.pk],
                "select_across": "0",
                "index": "0",
            },
        )
        self.assertTrue(CategoryModel.objects.filter(pk=self.a.pk).exists())

    def test_category_form_hidden_label_and_help(self):
        response = self.client.get(reverse("category_new"))
        self.assertContains(response, "پنهان شدن")
        self.assertContains(response, "تراکنش‌های قبلی بدون تغییر باقی می‌مانند")
