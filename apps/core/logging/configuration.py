"""Central logging configuration for development, tests and production."""

import logging
from pathlib import Path


def build_logging(directory: Path, *, production: bool = False, files: bool = True) -> dict:
    """Use local rotation or Linux watched files managed by external logrotate."""
    if production:
        logging.raiseExceptions = False
    handlers = {
        "console": {
            "class": "logging.StreamHandler",
            "level": "INFO",
            "formatter": "safe",
            "filters": ["request_context"],
        }
    }
    channels = ["console"]
    if files:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name, level, filters in (
            ("info", "INFO", ["info_only"]),
            ("warning", "WARNING", ["warning_only"]),
            ("error", "ERROR", []),
            ("security", "INFO", []),
            ("audit", "INFO", []),
        ):
            handler = {
                "class": (
                    "logging.handlers.WatchedFileHandler"
                    if production
                    else "logging.handlers.RotatingFileHandler"
                ),
                "filename": str(directory / f"{name}.log"),
                "level": level,
                "encoding": "utf-8",
                "formatter": "safe",
                "filters": ["request_context", *filters],
                "delay": True,
            }
            if not production:
                handler.update(maxBytes=10 * 1024 * 1024, backupCount=5)
            handlers[name] = handler
        channels += ["info", "warning", "error"]
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"safe": {"()": "apps.core.logging.formatters.RequestAwareFormatter"}},
        "filters": {
            "request_context": {"()": "apps.core.logging.filters.RequestContextFilter"},
            "info_only": {
                "()": "apps.core.logging.filters.ExactLevelFilter",
                "level": logging.INFO,
            },
            "warning_only": {
                "()": "apps.core.logging.filters.ExactLevelFilter",
                "level": logging.WARNING,
            },
        },
        "handlers": handlers,
        "root": {"handlers": channels, "level": "INFO"},
        "loggers": {
            "django": {"handlers": channels, "level": "INFO", "propagate": False},
            "django.server": {"handlers": ["console"], "level": "ERROR", "propagate": False},
            "django.request": {"handlers": channels, "level": "ERROR", "propagate": False},
            "drd.audit": {
                "handlers": ["console", "audit"] if files else ["console"],
                "level": "INFO",
                "propagate": False,
            },
            "drd.security": {
                "handlers": ["console", "security"] if files else ["console"],
                "level": "INFO",
                "propagate": False,
            },
            "django.security": {
                "handlers": ["console", "security"] if files else ["console"],
                "level": "WARNING",
                "propagate": False,
            },
        },
    }
