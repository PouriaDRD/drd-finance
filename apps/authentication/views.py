"""Session-backed authentication views; registration is controlled centrally."""

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from apps.core.security.client_info import login_metadata

from .forms import LoginForm, RegisterForm
from .login_redirects import safe_login_destination
from .models import LoginHistoryModel


class AccountLoginView(LoginView):
    """Use Django's safe redirect checks and record a successful login."""

    template_name = "auth/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_redirect_url(self):
        return safe_login_destination(self.request, super().get_redirect_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["csrf_retry"] = self.request.GET.get("retry") == "csrf"
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        LoginHistoryModel.objects.create(
            user=self.request.user,
            **login_metadata(self.request.META, trust_proxy=settings.APP_CONFIG.trust_proxy),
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
                LoginHistoryModel.objects.create(
                    user=user,
                    is_successful=True,
                    **login_metadata(request.META, trust_proxy=settings.APP_CONFIG.trust_proxy),
                )
        except IntegrityError:
            form.add_error(None, "ایجاد حساب ممکن نیست؛ اطلاعات را بررسی کنید.")
        else:
            login(request, user)
            return redirect("dashboard")
    return render(request, "auth/register.html", {"form": form})
