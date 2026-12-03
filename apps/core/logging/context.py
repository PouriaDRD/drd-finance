"""Request correlation without passing HTTP objects into domain services."""

from contextvars import ContextVar, Token

REQUEST_ID_HEADER = "X-Request-ID"
_request_id: ContextVar[str] = ContextVar("drd_request_id", default="-")


def get_request_id() -> str:
    """Return the server-generated correlation ID or the neutral fallback."""
    return _request_id.get()


def set_request_id(value: str) -> Token[str]:
    """Bind an ID for the lifetime of the current request."""
    return _request_id.set(value)


def reset_request_id(token: Token[str]) -> None:
    """Restore context even when request processing fails."""
    _request_id.reset(token)
