from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Configure the core domain."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
