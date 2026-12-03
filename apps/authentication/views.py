"""Session-backed authentication views; registration is opt-in."""

import os

from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .forms import LoginForm, RegisterForm
from .models import LoginHistoryModel


class AccountLoginView(LoginView):
    """Use Django's safe redirect checks and record a successful login."""

    template_name = "auth/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        LoginHistoryModel.objects.create(
            user=self.request.user,
            ip_address=self.request.META.get("REMOTE_ADDR") or None,
            user_agent=self.request.META.get("HTTP_USER_AGENT", "")[:2048],
            is_successful=True,
        )
        return response


@require_http_methods(["GET", "POST"])
def register(request):
    """Register only when explicitly enabled by the deployment owner."""
    if os.getenv("DRD_ALLOW_REGISTRATION") != "1":
        raise Http404
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegisterForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        LoginHistoryModel.objects.create(user=user, is_successful=True)
        return redirect("dashboard")
    return render(request, "auth/register.html", {"form": form})
