"""Render safe, human-readable logs without request or finance payloads."""

import logging
from pathlib import Path

from .context import get_request_id
from .events import Event
from .redaction import safe_identifier, safe_metadata


class RequestAwareFormatter(logging.Formatter):
    """Discard arbitrary message arguments and exception values by default.

    Third-party messages can contain SQL, credentials or private paths. Retain
    severity, logger, location and exception class, not the message or locals.
    """

    def format(self, record: logging.LogRecord) -> str:
        event = getattr(record, "drd_event", None)
        if isinstance(event, Event):
            message = event.value
            metadata = safe_metadata(getattr(record, "drd_metadata", None))
            if metadata:
                message += " " + metadata
        else:
            message = "framework.event"
        timestamp = self.formatTime(record, "%d/%b/%Y %H:%M:%S")
        request_id = safe_identifier(get_request_id())
        location = f"{record.module}:{record.lineno}"
        result = (
            f"[{timestamp}] [{record.levelname}] [{record.name}] "
            f"[{location}] [request_id={request_id}] {message}"
        )
        if record.exc_info and record.exc_info[0]:
            result += f" exception={record.exc_info[0].__name__}"
            frame = record.exc_info[2]
            while frame and frame.tb_next:
                frame = frame.tb_next
            if frame:
                filename = Path(frame.tb_frame.f_code.co_filename).name
                result += f" at={filename}:{frame.tb_lineno}"
        return result
