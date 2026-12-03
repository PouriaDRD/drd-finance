from django.apps import AppConfig


class AuthenticationConfig(AppConfig):
    """Configure the authentication domain."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.authentication"
