from django.apps import AppConfig


class FinanceConfig(AppConfig):
    """Configure the finance domain."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.finance"
