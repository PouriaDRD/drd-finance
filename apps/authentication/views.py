"""Session-backed authentication views; registration is controlled centrally."""

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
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
    """Create only ordinary users; never accept role/status from the browser."""
    if not settings.APP_CONFIG.registration:
        raise Http404
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegisterForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                LoginHistoryModel.objects.create(user=user, is_successful=True)
        except IntegrityError:
            form.add_error(None, "ایجاد حساب ممکن نیست؛ اطلاعات را بررسی کنید.")
        else:
            login(request, user)
            return redirect("dashboard")
    return render(request, "auth/register.html", {"form": form})
