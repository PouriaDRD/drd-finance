"""Public and authenticated application routes."""

from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.http import JsonResponse
from django.urls import path
from django.views.generic import TemplateView

from apps.authentication.views import AccountLoginView, register
from apps.dashboard.views import dashboard

urlpatterns = [
    path("", TemplateView.as_view(template_name="home.html"), name="home"),
    path("auth/login/", AccountLoginView.as_view(), name="login"),
    path("auth/register/", register, name="register"),
    path("auth/logout/", LogoutView.as_view(), name="logout"),
    path("panel/dashboard/", dashboard, name="dashboard"),
    path("admin/", admin.site.urls),
    path("healthz/", lambda request: JsonResponse({"status": "ok"})),
]
admin.site.site_header = "DRD Finance Administration"
