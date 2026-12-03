"""Observe authentication events without recording credentials or identities."""

import logging

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from .events import Event, emit

logger = logging.getLogger("drd.security")


@receiver(user_logged_in, dispatch_uid="drd.logging.login")
def login_succeeded(sender, **kwargs):
    """Record an established Django authentication session."""
    emit(logger, Event.LOGIN_SUCCEEDED)


@receiver(user_login_failed, dispatch_uid="drd.logging.login_failed")
def login_failed(sender, **kwargs):
    """Record failure without inspecting the credentials signal payload."""
    emit(logger, Event.LOGIN_FAILED, logging.WARNING)


@receiver(user_logged_out, dispatch_uid="drd.logging.logout")
def logout_completed(sender, **kwargs):
    """Record logout without copying session details."""
    emit(logger, Event.LOGOUT)
