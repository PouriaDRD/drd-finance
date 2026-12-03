"""Synthetic concurrent HTTP writes under two Gunicorn workers and SQLite WAL.

Linux-only, no sudo, no real domain, no persistent application data or port changes.
"""

from __future__ import annotations

import concurrent.futures
import http.client
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
HOST = "finance-qa.example.invalid"
ORIGIN = "https://" + HOST
USERS = 4
WRITES = 8
PASSWORD = "Synthetic-linux-load-932!"


def environment(root):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("DRD_", "PYTHON", "PIP_", "GIT_"))
        and k.upper() not in {"DJANGO_SETTINGS_MODULE", "DJANGO_ALLOW_ASYNC_UNSAFE"}
    }
    env.update(
        DRD_DATA_ROOT=str(root),
        DRD_SECRET_KEY=secrets.token_urlsafe(64),
        DRD_ALLOWED_HOSTS=HOST,
        DRD_PUBLIC_ORIGIN=ORIGIN,
        DRD_TRUST_PROXY="1",
        DRD_ALLOW_REGISTRATION="0",
        DRD_DEBUG_TOOLBAR="0",
        DRD_RATE_LIMIT="1000",
        DRD_WRITE_LIMIT="100",
        DJANGO_SETTINGS_MODULE="config.settings.production",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
    )
    return env


class HTTP:
    def __init__(self, port):
        self.port = port
        self.cookies = SimpleCookie()

    def request(self, method, path, values=None):
        headers = {
            "Host": HOST,
            "X-Forwarded-Proto": "https",
            "Origin": ORIGIN,
            "Referer": ORIGIN + path,
        }
        if self.cookies:
            headers["Cookie"] = "; ".join(
                f"{key}={value.value}" for key, value in self.cookies.items()
            )
        body = None
        if values is not None:
            body = urlencode({**values, "csrfmiddlewaretoken": self.cookies["csrftoken"].value})
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)) as connection:
            connection.request(method, path, body=body, headers=headers)
            result = connection.getresponse()
            for key, value in result.getheaders():
                if key.lower() == "set-cookie":
                    self.cookies.load(value)
            return result.status, result.read(2 * 1024 * 1024), result.getheader("Location", "")


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def work(port, index, category, barrier):
    client = HTTP(port)
    require(client.request("GET", "/auth/login/")[0] == 200, "login_get")
    require(
        client.request(
            "POST",
            "/auth/login/",
            {"username": f"load-{index}@example.invalid", "password": PASSWORD},
        )[0]
        == 302,
        "login_post",
    )
    require(client.request("GET", "/panel/finance/transactions/new/")[0] == 200, "transaction_form")
    barrier.wait(timeout=30)
    elapsed = []
    for i in range(WRITES):
        start = time.monotonic()
        status, _, location = client.request(
            "POST",
            "/panel/finance/transactions/new/",
            {
                "category": category,
                "date": "1402/01/01",
                "amount": str(i + 1),
                "description": f"load-{index}-{i}",
            },
        )
        require(status == 302 and "/panel/finance/transactions/" in location, "concurrent_write")
        elapsed.append((time.monotonic() - start) * 1000)
        status, data, _ = client.request("GET", "/panel/finance/transactions/?year=1402&month=1")
        require(status == 200 and f"load-{index}-{i}".encode() in data, "read_after_write")
    return elapsed


def main():
    if not sys.platform.startswith("linux"):
        raise SystemExit("Linux required; this is a separate real Linux release gate.")
    import threading

    with tempfile.TemporaryDirectory(prefix="drd-gunicorn-qa-") as temp:
        root = Path(temp).resolve()
        env = environment(root)

        def manage(*args):
            proc = subprocess.run(
                [sys.executable, "manage.py", *args],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=120,
                check=False,
            )
            require(proc.returncode == 0, f"manage_{args[0]}")
            return proc.stdout

        manage("migrate", "--noinput")
        seed = "import json; from apps.accounts.models import UserModel; from apps.finance.services.category import save_category; print(json.dumps([str(save_category(user=UserModel.objects.create_user(f'load-{i}@example.invalid', 'Synthetic-linux-load-932!'), name='Synthetic load', kind='expense').pk) for i in range(4)]))"
        output = manage("shell", "-c", seed).decode().splitlines()
        categories = json.loads(output[-1])
        require(len(categories) == USERS, "seed_count")
        with socket.socket() as listener, (root / "gunicorn.log").open("wb") as log:
            listener.bind(("127.0.0.1", 0))
            listener.listen(128)
            port = listener.getsockname()[1]
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "gunicorn",
                    "config.wsgi:application",
                    "--workers",
                    "2",
                    "--bind",
                    f"fd://{listener.fileno()}",
                    "--timeout",
                    "40",
                    "--access-logfile",
                    os.devnull,
                ],
                cwd=ROOT,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                pass_fds=(listener.fileno(),),
            )
            try:
                for _ in range(60):
                    require(proc.poll() is None, "gunicorn_start")
                    try:
                        if HTTP(port).request("GET", "/readyz/")[0] == 200:
                            break
                    except (OSError, http.client.HTTPException):
                        pass
                    time.sleep(0.25)
                else:
                    raise RuntimeError("gunicorn_readiness")
                barrier = threading.Barrier(USERS)
                with concurrent.futures.ThreadPoolExecutor(max_workers=USERS) as pool:
                    futures = [
                        pool.submit(work, port, i, category, barrier)
                        for i, category in enumerate(categories)
                    ]
                    times = [value for future in futures for value in future.result(timeout=240)]
                require(len(times) == USERS * WRITES, "completed_writes")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=50)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
        db = root / "db.sqlite3"
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            require(conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "integrity")
            require(conn.execute("PRAGMA foreign_key_check").fetchone() is None, "foreign_keys")
            counts = conn.execute(
                "SELECT count(*),sum(amount) FROM finance_transactionmodel GROUP BY user_id"
            ).fetchall()
            require(
                counts == [(WRITES, -(WRITES * (WRITES + 1) // 2))] * USERS,
                "exact_per_owner_totals",
            )
            require(conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal", "wal_mode")
        ordered = sorted(times)
        print(
            json.dumps(
                {
                    "status": "PASS",
                    "workers": 2,
                    "users": USERS,
                    "writes": len(times),
                    "exact_owner_totals": True,
                    "write_p95_ms": round(ordered[(95 * len(ordered) - 1) // 100], 2),
                    "sqlite_integrity": "ok",
                    "scope": "synthetic_loopback",
                },
                sort_keys=True,
            )
        )


if __name__ == "__main__":
    main()
