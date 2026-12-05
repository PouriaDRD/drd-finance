"""Track successful authentication without changing the existing login history."""

from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver

from .sessions import register_session, track_logout


@receiver(user_logged_in, dispatch_uid="drd.account_session.login")
def session_started(sender, request, user, **kwargs):
    if request is not None:
        register_session(request, user)


@receiver(user_logged_out, dispatch_uid="drd.account_session.logout")
def session_ended(sender, request, user, **kwargs):
    if request is not None:
        track_logout(request, user)
