"""Request-scoped correlation IDs generated inside the trust boundary."""

from uuid import uuid4

from .context import REQUEST_ID_HEADER, reset_request_id, set_request_id


class RequestIdMiddleware:
    """Never reuse a client identifier that could carry private information."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request_id = str(uuid4())
        token = set_request_id(request_id)
        try:
            response = self.get_response(request)
            response[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            reset_request_id(token)
