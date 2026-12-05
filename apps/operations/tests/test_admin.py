"""Full-project Django authorization and CSRF regression gates."""

import tempfile
from pathlib import Path
from unittest import mock
from uuid import uuid4

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.enums import UserRole
from apps.accounts.models import UserModel
from apps.operations.engine import Engine


class OperationsAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_superuser(
            "operations-owner@example.invalid", "Synthetic-operator-931!"
        )
        cls.staff = UserModel.objects.create_user(
            "operations-staff@example.invalid", "Synthetic-staff-931!", role=UserRole.ADMIN
        )
        cls.member = UserModel.objects.create_user(
            "operations-member@example.invalid", "Synthetic-member-931!"
        )

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.enterContext(override_settings(DATA_ROOT=self.root))
        self.url = reverse("operations:center")
        self.submit = reverse("operations:submit")

    def test_guest_and_member_blocked(self):
        self.assertIn(self.client.get(self.url).status_code, {302, 403})
        self.client.force_login(self.member)
        self.assertIn(self.client.get(self.url).status_code, {302, 403})

    def test_staff_is_not_operator(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.submit, {"operation": "backup"}).status_code, 403)

    def test_owner_can_view_and_request(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.url), "Operations center", status_code=200)
        self.assertEqual(self.client.get(self.submit).status_code, 405)
        job_id = str(uuid4())
        self.assertEqual(
            self.client.post(
                self.submit, {"operation": "backup", "request_id": job_id}
            ).status_code,
            302,
        )
        row = Engine(self.root)._load(job_id)
        self.assertEqual(row["state"], "queued")
        self.assertEqual(row["actor"], str(self.owner.pk))

    def test_csrf_required_and_unknown_action_rejected(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(self.submit, {"operation": "backup"}).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(self.submit, {"operation": "shell", "request_id": str(uuid4())})
        self.assertEqual(Engine(self.root).list(), [])

    def test_wrong_restore_password_never_queues(self):
        self.client.force_login(self.owner)
        bid = str(uuid4())
        self.client.post(
            self.submit,
            {
                "operation": "restore",
                "backup_id": bid,
                "confirm": bid,
                "password": "wrong",
                "request_id": str(uuid4()),
            },
        )
        self.assertEqual(Engine(self.root).list(), [])

    def test_health_is_generic(self):
        self.assertJSONEqual(self.client.get(reverse("livez")).content, {"status": "ok"})
        result = self.client.get(reverse("readyz"))
        self.assertEqual(result.status_code, 503)
        self.assertJSONEqual(result.content, {"status": "unavailable"})

    def test_backup_selection_and_single_catalog_read(self):
        self.client.force_login(self.owner)
        bid = str(uuid4())
        catalog = [{"backup_id": bid, "encrypted_bytes": 100, "modified": 1}]
        with mock.patch("apps.operations.views.BackupStore.list", return_value=catalog) as listing:
            response = self.client.get(self.url)
        self.assertEqual(listing.call_count, 1)
        self.assertContains(
            response, '<select name="backup_id" required autocomplete="off">', count=2
        )
        self.assertContains(response, f'<option value="{bid}">{bid}</option>', count=2)
        self.assertContains(response, "Not in recent history")
        self.assertContains(response, 'autocomplete="current-password"')
