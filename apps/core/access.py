"""One access policy for administration and the private workspace."""

from django.conf import settings
from django.shortcuts import redirect


def can_manage(user):
    """Use Django's existing active/staff policy; never grant model permissions."""
    return bool(user.is_authenticated and user.is_active and user.is_staff)


class AdminAccessMiddleware:
    """Reject every direct admin request from guests and non-staff accounts."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        prefix = "/" + settings.APP_CONFIG.admin_path.strip("/")
        path = request.path_info
        if (path == prefix or path.startswith(prefix + "/")) and not can_manage(request.user):
            response = redirect("home")
            response["Cache-Control"] = "no-store, private"
            return response
        return self.get_response(request)


def workspace_context(request):
    """Distinguish public pages from the authenticated /panel/ workspace."""
    return {
        "panel_workspace": bool(
            request.user.is_authenticated and request.path_info.startswith("/panel/")
        ),
        "can_manage_system": can_manage(request.user),
    }
