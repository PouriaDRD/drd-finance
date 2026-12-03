"""History scan redaction and private-file detection in a disposable repository."""

import subprocess
import tempfile
from pathlib import Path
from django.test import SimpleTestCase
from scripts.audit_git_history import audit


class ReleaseHistoryTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.git("init", "-q", "--template=")
        self.git("config", "user.name", "Synthetic QA")
        self.git("config", "user.email", "qa@example.invalid")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], stderr=subprocess.PIPE)

    def commit(self, name, data):
        (self.root / name).write_bytes(data)
        self.git("add", "--", name)
        self.git("commit", "-qm", "synthetic fixture")

    def test_clean_history(self):
        self.commit("README.md", b"public source\n")
        self.assertEqual(audit(self.root)["status"], "PASS")

    def test_removed_private_file_remains_detectable(self):
        self.commit("private.db", b"synthetic-private-data")
        self.git("rm", "private.db")
        self.git("commit", "-qm", "remove fixture")
        result = audit(self.root)
        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertIn("private_or_nonregular_path", str(result))
        self.assertNotIn("synthetic-private-data", str(result))
        self.assertNotIn("private.db", str(result))

    def test_blank_assignment_never_consumes_the_next_line(self):
        self.commit(".env.example", b"DRD_SECRET_KEY=\r\nDRD_ALLOWED_HOSTS=localhost,127.0.0.1\r\n")
        self.assertEqual(audit(self.root)["status"], "PASS")

    def test_nonempty_same_line_candidate_remains_blocked(self):
        value = b"AbCdEf1234" * 4
        self.commit("config.txt", b"DRD_SECRET_KEY=" + value + b"\n")
        result = audit(self.root)
        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertIn("blob_secret_candidate", str(result))
        self.assertNotIn(value.decode(), str(result))

    def test_quoted_same_line_candidate_remains_blocked(self):
        value = b"XyZ9876543" * 4
        self.commit("config.txt", b'DRD_SECRET_KEY = "' + value + b'"\n')
        self.assertEqual(audit(self.root)["status"], "REVIEW_REQUIRED")
