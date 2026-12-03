from django.apps import AppConfig


class DashboardConfig(AppConfig):
    """Configure the dashboard domain."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.dashboard"
