"""Enrich log records and separate exact severity levels."""

import logging

from .context import get_request_id


class RequestContextFilter(logging.Filter):
    """Attach the current request ID without trusting caller-supplied extras."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id()
        return True


class ExactLevelFilter(logging.Filter):
    """Prevent warnings and errors from being duplicated into info.log."""

    def __init__(self, level: int) -> None:
        super().__init__()
        self.level = level

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno == self.level
