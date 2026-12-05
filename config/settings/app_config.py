"""Typed environment settings; no secrets are included in representations."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv


def flag(name: str, default: bool = False) -> bool:
    """Parse strict boolean values instead of treating arbitrary text as true."""
    value = os.getenv(name, str(int(default))).strip().lower()
    if value not in {"0", "1", "true", "false"}:
        raise ImproperlyConfigured(f"Invalid boolean: {name}")
    return value in {"1", "true"}


def number(name: str, default: int, maximum: int = 10000) -> int:
    """Validate bounded operational integers."""
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ImproperlyConfigured(f"Invalid integer: {name}") from exc
    if not 1 <= value <= maximum:
        raise ImproperlyConfigured(f"Out of range: {name}")
    return value


def items(name: str, default: str = "") -> tuple[str, ...]:
    """Read comma-separated settings without empty entries."""
    return tuple(v.strip() for v in os.getenv(name, default).split(",") if v.strip())


def origin(value: str) -> str:
    """Allow an exact HTTP(S) origin, without credentials or URL paths."""
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError as exc:
        raise ImproperlyConfigured("Invalid origin port or host.") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or "*" in value
        or any(char.isspace() for char in value)
    ):
        raise ImproperlyConfigured("Invalid public or CORS origin.")
    return value.rstrip("/")


@dataclass(frozen=True)
class AppConfig:
    """Single configuration contract for all environments."""

    data_root: Path
    static_root: Path
    secret_key: str = field(repr=False)
    admin_password: str = field(repr=False)
    admin_path: str
    admin_email: str
    public_origin: str
    allowed_hosts: tuple[str, ...]
    cors_origins: tuple[str, ...]
    csrf_origins: tuple[str, ...]
    registration: bool
    debug_toolbar: bool
    trust_proxy: bool
    rate_limit: int
    login_limit: int
    registration_limit: int
    write_limit: int
    backup_keep: int

    @classmethod
    def load(cls, base: Path) -> "AppConfig":
        """Read process environment first, then protected dotenv files."""
        root = Path(os.getenv("DRD_DATA_ROOT", str(base / "var"))).expanduser().resolve()
        load_dotenv(root / ".env", override=False)
        load_dotenv(base / ".env", override=False)
        admin = os.getenv("DRD_ADMIN_PATH", "admin").strip().strip("/")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", admin):
            raise ImproperlyConfigured("Invalid DRD_ADMIN_PATH.")
        if admin.lower() in {
            "auth",
            "panel",
            "static",
            "media",
            "healthz",
            "livez",
            "readyz",
            "api",
            "__debug__",
            "guide",
            "downloads",
        }:
            raise ImproperlyConfigured("Reserved DRD_ADMIN_PATH.")
        backup_keep = number("DRD_BACKUP_KEEP", 14, maximum=90)
        if backup_keep < 2:
            raise ImproperlyConfigured("Invalid DRD_BACKUP_KEEP.")
        return cls(
            data_root=root,
            static_root=Path(os.getenv("DRD_STATIC_ROOT", str(root / "staticfiles")))
            .expanduser()
            .resolve(),
            secret_key=os.getenv("DRD_SECRET_KEY", ""),
            admin_password=os.getenv("DRD_ADMIN_PASSWORD", ""),
            admin_path=admin + "/",
            admin_email=os.getenv("DRD_ADMIN_EMAIL", "").strip().lower(),
            public_origin=origin(os.getenv("DRD_PUBLIC_ORIGIN", "http://127.0.0.1:8000")),
            allowed_hosts=items("DRD_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]"),
            cors_origins=tuple(map(origin, items("DRD_CORS_ALLOWED_ORIGINS"))),
            csrf_origins=tuple(map(origin, items("DRD_CSRF_TRUSTED_ORIGINS"))),
            registration=flag("DRD_ALLOW_REGISTRATION", True),
            debug_toolbar=flag("DRD_DEBUG_TOOLBAR"),
            trust_proxy=flag("DRD_TRUST_PROXY"),
            rate_limit=number("DRD_RATE_LIMIT", 240),
            login_limit=number("DRD_LOGIN_LIMIT", 10),
            registration_limit=number("DRD_REGISTER_LIMIT", 5),
            write_limit=number("DRD_WRITE_LIMIT", 60),
            backup_keep=backup_keep,
        )
