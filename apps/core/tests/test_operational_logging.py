"""Regression tests for log privacy, correlation, severity and audit timing."""

import io
import logging
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.core.logging.configuration import build_logging
from apps.core.logging.context import get_request_id
from apps.core.logging.events import Event, emit
from apps.core.logging.filters import ExactLevelFilter
from apps.core.logging.formatters import RequestAwareFormatter
from apps.core.logging.http import HttpRequestLoggingMiddleware, resolve_http_log_level
from apps.core.logging.middleware import RequestIdMiddleware
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction, delete_transaction


class LoggingTests(TestCase):
    """Test safe output independently of file destinations."""

    def setUp(self):
        self.output = io.StringIO()
        self.logger = logging.Logger("test.private", logging.INFO)
        handler = logging.StreamHandler(self.output)
        handler.setFormatter(RequestAwareFormatter())
        self.logger.addHandler(handler)

    def test_arbitrary_text_and_exception_are_not_serialized(self):
        try:
            raise ValueError("private-description-123")
        except ValueError:
            self.logger.exception("password=%s", "private-password-456")
        result = self.output.getvalue()
        self.assertIn("exception=ValueError", result)
        self.assertIn("framework.event", result)
        self.assertNotIn("private-description-123", result)
        self.assertNotIn("private-password-456", result)

    def test_structured_event_allowlist(self):
        emit(
            self.logger,
            Event.HTTP_COMPLETED,
            method="GET",
            route="dashboard",
            status=200,
            duration_ms=1.25,
            description="private-description",
        )
        result = self.output.getvalue()
        self.assertIn("method=GET route=dashboard status=200 duration_ms=1.25", result)
        self.assertNotIn("private-description", result)

    def test_exact_level_and_http_status_mapping(self):
        for status, expected in ((200, 20), (302, 20), (403, 30), (500, 40)):
            self.assertEqual(resolve_http_log_level(status), expected)
        record = logging.LogRecord("x", 30, "x.py", 1, "x", (), None)
        self.assertTrue(ExactLevelFilter(30).filter(record))
        self.assertFalse(ExactLevelFilter(20).filter(record))

    def test_request_id_is_generated_and_context_is_reset(self):
        supplied = str(uuid4())
        request = RequestFactory().get("/private/", headers={"X-Request-ID": supplied})

        def respond(request):
            self.assertNotEqual(get_request_id(), "-")
            return HttpResponse(get_request_id())

        result = RequestIdMiddleware(respond)(request)
        self.assertEqual(result.content.decode(), result["X-Request-ID"])
        self.assertNotEqual(result["X-Request-ID"], supplied)
        self.assertEqual(str(UUID(result["X-Request-ID"])), result["X-Request-ID"])
        self.assertEqual(get_request_id(), "-")

    def test_context_is_reset_on_failure(self):
        def fail(request):
            raise RuntimeError("synthetic failure")

        with self.assertRaises(RuntimeError):
            RequestIdMiddleware(fail)(RequestFactory().get("/"))
        self.assertEqual(get_request_id(), "-")

    def test_http_does_not_capture_path_query_body_or_cookie(self):
        request = RequestFactory().post(
            "/private-path/?q=private-query",
            {"password": "private-body"},
            headers={"Cookie": "sessionid=private-cookie"},
        )
        with self.assertLogs("drd.http", level="INFO") as logs:
            HttpRequestLoggingMiddleware(lambda request: HttpResponse())(request)
        output = RequestAwareFormatter().format(logs.records[0])
        for token in ("private-path", "private-query", "private-body", "private-cookie"):
            self.assertNotIn(token, output)
        self.assertIn("route=unmatched", output)
        self.assertEqual(len(logs.records), 1)

    def test_file_configuration_and_test_isolation(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "logs"
            config = build_logging(path, files=False)
            self.assertFalse(path.exists())
            self.assertEqual(set(config["handlers"]), {"console"})
            config = build_logging(path)
            self.assertEqual(config["handlers"]["info"]["backupCount"], 5)
            self.assertEqual(
                set(config["handlers"]),
                {"console", "info", "warning", "error", "audit", "security"},
            )
            prod = build_logging(path, production=True)
            self.assertEqual(
                prod["handlers"]["info"]["class"], "logging.handlers.WatchedFileHandler"
            )

    def test_http_response_has_correlation_header(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(str(UUID(response["X-Request-ID"])), response["X-Request-ID"])


class AuditTests(TestCase):
    """Financial audit events are emitted after successful transactions only."""

    def test_audit_callback_and_private_amount(self):
        user = UserModel.objects.create_user("audit@example.invalid", "test-pass-12345")
        with self.assertLogs("drd.audit", level="INFO") as logs:
            with self.captureOnCommitCallbacks(execute=True):
                category = save_category(user=user, name="private-category", kind="expense")
                row = create_transaction(
                    user=user,
                    category_id=category.pk,
                    amount=987654321,
                    date=date(2023, 3, 21),
                    description="private-description",
                )
                delete_transaction(user=user, transaction_id=row.pk)
        output = "\n".join(RequestAwareFormatter().format(r) for r in logs.records)
        self.assertIn("finance.category.created", output)
        self.assertIn("finance.transaction.created", output)
        self.assertIn("finance.transaction.deleted", output)
        self.assertNotIn("private-description", output)
        self.assertNotIn("private-category", output)
        self.assertNotIn("987654321", output)
        self.assertNotIn(user.email, output)
