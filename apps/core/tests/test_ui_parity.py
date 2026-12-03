"""Regression coverage for independent locales, modal forms and owner data transfer."""

from datetime import date
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from apps.accounts.models import UserModel
from apps.core.presentation import (
    DiagnosticsLanguageMiddleware,
    InterfaceLanguageMiddleware,
    application_version,
)
from apps.finance.models import TransactionModel
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


class PresentationParityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_superuser(
            "ui@example.invalid", "synthetic-password-16"
        )
        cls.other = UserModel.objects.create_user(
            "other-ui@example.invalid", "synthetic-password-16"
        )
        cls.income = save_category(user=cls.owner, name="Synthetic salary", kind="income")
        cls.expense = save_category(user=cls.owner, name="Synthetic expense", kind="expense")
        cls.foreign = save_category(user=cls.other, name="Foreign", kind="income")

    def setUp(self):
        self.client.force_login(self.owner)

    def test_admin_locale_and_public_locale(self):
        admin = self.client.get(reverse("admin:index"))
        self.assertEqual(admin["Content-Language"], "en")
        self.assertContains(admin, 'lang="en"')
        self.assertContains(admin, application_version())
        panel = self.client.get(reverse("dashboard"))
        self.assertEqual(panel["Content-Language"], "fa")
        self.assertContains(panel, 'dir="rtl"')
        self.assertContains(panel, application_version())
        self.assertContains(panel, 'id="action-dialog"')
        self.assertContains(panel, reverse("export_center"))

    def test_category_direction_is_authoritative(self):
        form = self.client.get(reverse("transaction_new"))
        self.assertContains(form, 'data-kind="income"')
        self.assertContains(form, 'data-kind="expense"')
        self.assertNotContains(form, str(self.foreign.pk))
        for category, expected in ((self.income, 1234), (self.expense, -1234)):
            response = self.client.post(
                reverse("transaction_new"),
                {
                    "category": category.pk,
                    "amount": "۱٬۲۳۴",
                    "date": "1402/01/01",
                    "type": "expense" if expected > 0 else "income",
                },
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(TransactionModel.objects.get(category=category).amount, expected)

    def test_export_scope(self):
        create_transaction(
            user=self.owner,
            category_id=self.income.pk,
            amount=1234,
            date=date(2023, 3, 21),
            description="owned-export",
        )
        create_transaction(
            user=self.other,
            category_id=self.foreign.pk,
            amount=4321,
            date=date(2023, 3, 21),
            description="foreign-export",
        )
        for scope in ("year", "all"):
            result = self.client.get(
                reverse("export_month", args=["csv"]), {"year": 1402, "scope": scope}
            )
            self.assertContains(result, "owned-export")
            self.assertNotContains(result, "foreign-export")
        self.assertEqual(self.client.get(reverse("export_center")).status_code, 200)

    def test_import_requires_matching_preview(self):
        pk = uuid4()
        raw = f"id,date,persian_date,type,category,amount_toman,description\n{pk},2023-03-21,1402/01/01,income,Synthetic salary,1234,synthetic\n".encode()

        def upload(data=raw):
            return SimpleUploadedFile("report.csv", data, content_type="text/csv")

        url = reverse("import_file")
        self.client.post(url, {"action": "apply", "file": upload()})
        self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())
        preview = self.client.post(url, {"action": "preview", "file": upload()})
        proof = preview.context["proof"]
        self.assertTrue(proof)
        self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())
        self.client.post(
            url, {"action": "apply", "proof": proof, "file": upload(raw.replace(b"1234", b"1235"))}
        )
        self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())
        self.client.post(url, {"action": "apply", "proof": proof, "file": upload()})
        self.assertEqual(TransactionModel.objects.get(pk=pk).amount, 1234)


class LanguageScopeTests(SimpleTestCase):
    def test_outer_diagnostics_and_inner_user_language(self):
        def view(request):
            self.assertEqual(translation.get_language(), "fa")
            return HttpResponse("ok")

        def diagnostics(request):
            self.assertEqual(translation.get_language(), "en")
            response = InterfaceLanguageMiddleware(view)(request)
            self.assertEqual(translation.get_language(), "en")
            return response

        with translation.override("fa"):
            response = DiagnosticsLanguageMiddleware(diagnostics)(RequestFactory().get("/"))
            self.assertEqual(translation.get_language(), "fa")
        self.assertEqual(response["Content-Language"], "fa")
