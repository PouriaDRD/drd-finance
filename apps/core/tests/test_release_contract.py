"""Cross-domain regression cases; all data is synthetic and per-test isolated."""

import csv
import io
import tempfile
import time
from datetime import date
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.core import signing
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.authentication.models import LoginHistoryModel
from apps.core.templatetags.operations_format import storage_size
from apps.finance.models import CategoryModel, TransactionModel
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction
from apps.operations.engine import Engine

PASSWORD = "Synthetic-release-strong-932!"  # test fixture, never a real credential
PRIVATE_ROUTES = (
    ("dashboard", ()),
    ("profile", ()),
    ("password_change", ()),
    ("panel_guide", ()),
    ("categories", ()),
    ("category_new", ()),
    ("transactions", ()),
    ("transaction_new", ()),
    ("reports", ()),
    ("import_file", ()),
    ("export_template", ()),
    ("export_month", ("csv",)),
    ("export_month", ("xlsx",)),
)
READ_ONLY_ROUTES = (
    ("profile", ()),
    ("categories", ()),
    ("transactions", ()),
    ("reports", ()),
    ("export_template", ()),
    ("export_month", ("csv",)),
    ("export_month", ("xlsx",)),
    ("operations:center", ()),
    ("operations:logs", ()),
    ("livez", ()),
    ("readyz", ()),
)


class StorageFormatTests(SimpleTestCase):
    def test_exact_bytes(self):
        for value, expected in ((0, "0 B"), (999, "999 B"), (1000, "1.00 kB")):
            with self.subTest(value=value):
                self.assertEqual(storage_size(value), expected)

    def test_si_boundaries(self):
        for value, expected in (
            (10**6, "1.00 MB"),
            (10**9, "1.00 GB"),
            (10**12, "1.00 TB"),
            (10**15, "1.00 PB"),
        ):
            with self.subTest(value=value):
                self.assertEqual(storage_size(value), expected)

    def test_disk_example(self):
        self.assertEqual(storage_size(250488725504), "250.49 GB")

    def test_unknown_values(self):
        for value in (None, "", "1000", -1, True, 1.5):
            with self.subTest(value=value):
                self.assertEqual(storage_size(value), "—")


class ReleaseContractTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_superuser(
            "rc-owner@example.invalid", PASSWORD, name="Synthetic owner"
        )
        cls.member = UserModel.objects.create_user("rc-member@example.invalid", PASSWORD)
        cls.staff = UserModel.objects.create_user(
            "rc-staff@example.invalid", PASSWORD, role="admin"
        )
        cls.category = save_category(user=cls.owner, name="Release expense", kind="expense")
        cls.foreign = save_category(user=cls.member, name="Release foreign", kind="income")
        cls.foreign_row = create_transaction(
            user=cls.member,
            category_id=cls.foreign.pk,
            amount=987654,
            date=date(2023, 3, 21),
            description="foreign-private-fixture",
        )

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.enterContext(override_settings(DATA_ROOT=self.root))

    def login(self):
        self.client.force_login(self.owner)

    def upload(
        self,
        pk,
        *,
        amount=-1234,
        category="Release expense",
        description="synthetic",
        name="test.csv",
    ):
        text = f"id,date,persian_date,type,category,amount_toman,description\n{pk},2023-03-21,1402/01/01,expense,{category},{amount},{description}\n"
        return SimpleUploadedFile(name, text.encode(), content_type="text/csv")

    def test_all_private_routes_require_login(self):
        for route, args in PRIVATE_ROUTES:
            with self.subTest(route=route, args=args):
                response = self.client.get(reverse(route, args=args))
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))

    def test_all_private_routes_are_no_store_noindex(self):
        self.login()
        for route, args in PRIVATE_ROUTES:
            with self.subTest(route=route, args=args):
                response = self.client.get(reverse(route, args=args))
                self.assertEqual(response.status_code, 200)
                self.assertIn("no-store", response["Cache-Control"])
                self.assertIn("noindex", response["X-Robots-Tag"])

    def test_public_shell_works_for_guest(self):
        for route in (
            "home",
            "guide",
            "login",
            "robots",
            "sitemap",
            "manifest",
            "service_worker",
            "livez",
            "healthz",
        ):
            with self.subTest(route=route):
                self.assertEqual(self.client.get(reverse(route)).status_code, 200)

    def test_admin_root_keeps_permission_aware_groups(self):
        self.login()
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, 'id="admin-operations"')
        self.assertContains(response, reverse("operations:center"))
        self.assertContains(response, reverse("operations:logs"))
        for route in (
            "admin:accounts_usermodel_changelist",
            "admin:accounts_usermodel_add",
            "admin:authentication_loginhistorymodel_changelist",
            "admin:auth_group_changelist",
            "admin:finance_categorymodel_changelist",
            "admin:finance_transactionmodel_changelist",
        ):
            self.assertContains(response, reverse(route))
        self.assertContains(response, "Recent actions")
        self.assertEqual(response["Content-Language"], "en")

    def test_staff_without_permissions_has_no_operations_group(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("admin:index"))
        self.assertNotContains(response, 'id="admin-operations"')
        self.assertNotContains(response, reverse("operations:center"))
        self.assertNotContains(response, reverse("admin:accounts_usermodel_add"))

    def test_member_and_guest_blocked_at_admin_root(self):
        for user in (None, self.member):
            self.client.logout()
            if user:
                self.client.force_login(user)
            self.assertRedirects(self.client.get(reverse("admin:index")), reverse("home"))

    def test_operations_metric_units_and_no_raw_display(self):
        self.login()
        metrics = {
            "ready": True,
            "cpu_percent": 0,
            "memory_percent": 0,
            "disk_free_bytes": 250488725504,
            "disk_total_bytes": 10**12,
            "backup_count": 0,
        }
        with patch("apps.operations.views.diagnostics", return_value=metrics):
            response = self.client.get(reverse("operations:center"))
        self.assertContains(response, "250.49 GB")
        self.assertContains(response, "1.00 TB")
        self.assertContains(response, 'title="250488725504 bytes"')
        self.assertNotContains(response, "Disk free (bytes)")
        self.assertContains(response, "0%")

    def test_operations_unavailable_metrics(self):
        self.login()
        with patch("apps.operations.views.diagnostics", side_effect=OSError):
            response = self.client.get(reverse("operations:center"))
        self.assertContains(response, "Unknown")
        self.assertContains(response, "Operations storage is unavailable")
        self.assertNotContains(response, ">None%<")

    def test_operation_forms_preserve_csrf_and_actions(self):
        self.login()
        response = self.client.get(reverse("operations:center"))
        for value in ("backup", "verify", "restore"):
            self.assertContains(response, f'name="operation" value="{value}"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'name="confirm"')
        self.assertContains(response, 'autocomplete="current-password"')
        self.assertEqual(Engine(self.root).list(), [])

    def test_admin_operations_direct_staff_denial(self):
        self.client.force_login(self.staff)
        for route in ("operations:center", "operations:logs"):
            self.assertEqual(self.client.get(reverse(route)).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("operations:submit"), {"operation": "backup"}).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("operations:download", args=[uuid4()])).status_code, 403
        )

    def test_read_only_endpoints_reject_post(self):
        self.login()
        for route, args in READ_ONLY_ROUTES:
            with self.subTest(route=route, args=args):
                self.assertEqual(self.client.post(reverse(route, args=args), {}).status_code, 405)

    def test_operation_submit_get_rejected(self):
        self.login()
        self.assertEqual(self.client.get(reverse("operations:submit")).status_code, 405)
        self.assertEqual(Engine(self.root).list(), [])

    def test_missing_csrf_on_mutations(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        routes = (
            ("password_change", ()),
            ("category_new", ()),
            ("transaction_new", ()),
            ("import_file", ()),
            ("logout", ()),
            ("operations:submit", ()),
            ("operations:cancel", (uuid4(),)),
        )
        for route, args in routes:
            with self.subTest(route=route):
                self.assertEqual(client.post(reverse(route, args=args), {}).status_code, 403)

    def test_profile_history_escapes_and_is_owner_only(self):
        self.login()
        LoginHistoryModel.objects.create(
            user=self.owner, browser="<script>owned-fixture</script>", is_successful=False
        )
        LoginHistoryModel.objects.create(
            user=self.member, browser="foreign-browser-fixture", is_successful=True
        )
        response = self.client.get(reverse("profile"), {"user": self.member.pk})
        self.assertContains(response, self.owner.email)
        self.assertContains(response, "&lt;script&gt;owned-fixture&lt;/script&gt;")
        self.assertNotContains(response, "<script>owned-fixture</script>")
        self.assertNotContains(response, "foreign-browser-fixture")
        self.assertNotContains(response, self.owner.password)
        self.assertContains(response, 'data-modal href="' + reverse("password_change") + '"')

    def test_profile_pagination_and_invalid_page(self):
        self.login()
        LoginHistoryModel.objects.bulk_create(
            [LoginHistoryModel(user=self.owner, browser=f"fixture-{i}") for i in range(25)]
        )
        response = self.client.get(reverse("profile"), {"page": 2})
        self.assertEqual(response.context["rows"].number, 2)
        self.assertLessEqual(len(response.context["rows"]), 20)
        self.assertEqual(
            self.client.get(reverse("profile"), {"page": "bad"}).context["rows"].number, 1
        )

    def test_password_change_invalid_old_password(self):
        self.login()
        response = self.client.post(
            reverse("password_change"),
            {
                "old_password": "wrong",
                "new_password1": "Other-strong-fixture-941!",
                "new_password2": "Other-strong-fixture-941!",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password(PASSWORD))

    def test_password_change_keeps_current_session(self):
        self.login()
        new = "Other-strong-fixture-941!"
        response = self.client.post(
            reverse("password_change"),
            {"old_password": PASSWORD, "new_password1": new, "new_password2": new},
        )
        self.assertRedirects(response, reverse("profile"))
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password(new))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_foreign_category_never_editable(self):
        self.login()
        url = reverse("category_edit", args=[self.foreign.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(
            self.client.post(url, {"name": "tampered", "kind": "expense"}).status_code, 404
        )
        self.foreign.refresh_from_db()
        self.assertEqual(self.foreign.name, "Release foreign")

    def test_foreign_transaction_never_editable(self):
        self.login()
        url = reverse("transaction_edit", args=[self.foreign_row.pk])
        self.assertEqual(
            self.client.post(
                url, {"category": self.category.pk, "amount": "1", "date": "1402/01/01"}
            ).status_code,
            404,
        )
        self.foreign_row.refresh_from_db()
        self.assertEqual(self.foreign_row.amount, 987654)

    def test_delete_requires_post_and_is_owner_scoped(self):
        self.login()
        row = create_transaction(
            user=self.owner, category_id=self.category.pk, amount=321, date=date(2023, 3, 21)
        )
        url = reverse("transaction_delete", args=[row.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(TransactionModel.objects.filter(pk=row.pk).exists())
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertFalse(TransactionModel.objects.filter(pk=row.pk).exists())
        self.assertTrue(TransactionModel.objects.filter(pk=self.foreign_row.pk).exists())

    def test_reports_period_totals(self):
        self.login()
        create_transaction(
            user=self.owner, category_id=self.category.pk, amount=200, date=date(2023, 3, 21)
        )
        create_transaction(
            user=self.owner, category_id=self.category.pk, amount=300, date=date(2023, 4, 21)
        )
        for period, expected in (("month", 200), ("year", 500)):
            response = self.client.get(
                reverse("reports"), {"year": 1402, "month": 1, "period": period}
            )
            self.assertEqual(response.context["summary"]["expense"], expected)
            self.assertEqual(response.context["summary"]["income"], 0)

    def test_transfer_markup_native_and_proof_absent(self):
        self.login()
        response = self.client.get(reverse("import_file"))
        for marker in (
            "data-drop-zone",
            "data-file-name",
            "data-file-clear",
            "data-file-error",
            'name="file"',
            'type="file"',
            'enctype="multipart/form-data"',
            'name="proof"',
            "data-calendar-period",
            'aria-current="step"',
        ):
            self.assertContains(response, marker)
        self.assertNotContains(response, 'value="apply"')
        self.assertContains(response, reverse("export_template"))

    def test_preview_step_preserves_proof_and_apply(self):
        self.login()
        pk = uuid4()
        response = self.client.post(
            reverse("import_file"), {"action": "preview", "file": self.upload(pk)}
        )
        self.assertTrue(response.context["proof"])
        self.assertContains(response, 'value="apply"')
        self.assertContains(response, "پیش‌نمایش موفق؛ هیچ داده‌ای ثبت نشد")
        self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())

    def test_preview_and_apply_http_roundtrip(self):
        self.login()
        pk = uuid4()
        url = reverse("import_file")
        response = self.client.post(url, {"action": "preview", "file": self.upload(pk)})
        proof = response.context["proof"]
        response = self.client.post(
            url, {"action": "apply", "proof": proof, "file": self.upload(pk)}
        )
        self.assertContains(response, "ثبت موفق")
        self.assertEqual(TransactionModel.objects.get(pk=pk).amount, -1234)
        self.assertNotContains(response, 'value="apply"')
        response = self.client.post(
            url, {"action": "apply", "proof": proof, "file": self.upload(pk)}
        )
        self.assertEqual(response.context["result"]["skipped"], 1)
        self.assertEqual(TransactionModel.objects.filter(pk=pk).count(), 1)

    def test_expired_preview_proof(self):
        self.login()
        pk = uuid4()
        url = reverse("import_file")
        with patch.object(
            signing.TimestampSigner,
            "timestamp",
            return_value=signing.b62_encode(int(time.time()) - 901),
        ):
            preview = self.client.post(url, {"action": "preview", "file": self.upload(pk)})
        self.assertTrue(preview.context["proof"])
        self.client.post(
            url, {"action": "apply", "proof": preview.context["proof"], "file": self.upload(pk)}
        )
        self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())

    def test_cross_owner_preview_proof(self):
        self.login()
        pk = uuid4()
        url = reverse("import_file")
        proof = self.client.post(url, {"action": "preview", "file": self.upload(pk)}).context[
            "proof"
        ]
        self.client.force_login(self.member)
        self.client.post(url, {"action": "apply", "proof": proof, "file": self.upload(pk)})
        self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())

    def test_invalid_upload_type_and_missing_file(self):
        self.login()
        pk = uuid4()
        url = reverse("import_file")
        for payload in (
            {"action": "preview"},
            {"action": "preview", "file": self.upload(pk, name="bad.txt")},
            {"action": "unexpected", "file": self.upload(pk)},
        ):
            response = self.client.post(url, payload)
            self.assertFalse(response.context["proof"])
            self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())

    def test_import_multi_file_no_writes(self):
        self.login()
        pk = uuid4()
        response = self.client.post(
            reverse("import_file"),
            {"action": "preview", "file": [self.upload(pk), self.upload(uuid4())]},
        )
        self.assertIn(response.status_code, (200, 400, 413))
        self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())

    def test_csv_export_scope_and_exact_amount(self):
        self.login()
        row = create_transaction(
            user=self.owner, category_id=self.category.pk, amount=2**63 - 1, date=date(2023, 3, 21)
        )
        response = self.client.get(reverse("export_month", args=["csv"]), {"scope": "all"})
        records = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["id"], str(row.pk))
        self.assertEqual(records[0]["amount_toman"], str(-(2**63 - 1)))

    def test_unknown_export_format_and_scope_rejected(self):
        self.login()
        self.assertEqual(self.client.get(reverse("export_month", args=["json"])).status_code, 404)
        self.assertEqual(
            self.client.get(reverse("export_month", args=["csv"]), {"scope": "other"}).status_code,
            404,
        )

    def test_csv_template_matches_import_header(self):
        from apps.finance.services.importing import HEADERS

        self.login()
        response = self.client.get(reverse("export_template"))
        self.assertEqual(
            list(csv.reader(io.StringIO(response.content.decode("utf-8-sig")))), [list(HEADERS)]
        )
        self.assertIn("attachment", response["Content-Disposition"])

    def test_operation_unknown_backup_not_downloadable(self):
        self.login()
        self.assertEqual(
            self.client.get(reverse("operations:download", args=[uuid4()])).status_code, 404
        )

    def test_operations_log_source_allowlist(self):
        self.login()
        response = self.client.get(reverse("operations:logs"), {"source": "../.env"})
        self.assertEqual(response.status_code, 400)
        self.assertNotContains(response, "DRD_SECRET_KEY", status_code=400)

    def test_finance_read_only_admin_no_writes(self):
        self.login()
        for route, pk in (
            ("admin:finance_categorymodel_change", self.foreign.pk),
            ("admin:finance_transactionmodel_change", self.foreign_row.pk),
        ):
            self.assertEqual(self.client.post(reverse(route, args=[pk]), {}).status_code, 403)
        self.assertTrue(CategoryModel.objects.filter(pk=self.foreign.pk).exists())
        self.assertTrue(TransactionModel.objects.filter(pk=self.foreign_row.pk).exists())
