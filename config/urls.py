"""Public, authenticated, administrative and operational URL contracts."""

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LogoutView, PasswordChangeView
from django.urls import include, path, reverse_lazy
from django.views.generic import TemplateView

from apps.accounts.views import profile, session_revoke
from apps.authentication.views import AccountLoginView, register
from apps.core import seo
from apps.dashboard.views import dashboard
from apps.operations import views as operations_views

urlpatterns = [
    path("", TemplateView.as_view(template_name="home.html"), name="home"),
    path("guide/", TemplateView.as_view(template_name="guide.html"), name="guide"),
    path("downloads/", TemplateView.as_view(template_name="downloads.html"), name="downloads"),
    path(
        "panel/guide/",
        login_required(TemplateView.as_view(template_name="guide.html")),
        name="panel_guide",
    ),
    path("auth/login/", AccountLoginView.as_view(), name="login"),
    path("auth/register/", register, name="register"),
    path("auth/logout/", LogoutView.as_view(), name="logout"),
    path("panel/account/", profile, name="profile"),
    path("panel/account/sessions/<uuid:session_id>/revoke/", session_revoke, name="session_revoke"),
    path(
        "panel/account/password/",
        PasswordChangeView.as_view(
            template_name="accounts/password.html", success_url=reverse_lazy("profile")
        ),
        name="password_change",
    ),
    path("panel/dashboard/", dashboard, name="dashboard"),
    path("panel/finance/", include("apps.finance.urls")),
    path(settings.APP_CONFIG.admin_path + "operations/", include("apps.operations.urls")),
    path(settings.APP_CONFIG.admin_path, admin.site.urls),
    path("healthz/", operations_views.live, name="healthz"),
    path("livez/", operations_views.live, name="livez"),
    path("readyz/", operations_views.ready, name="readyz"),
    path("robots.txt", seo.robots, name="robots"),
    path("sitemap.xml", seo.sitemap, name="sitemap"),
    path("favicon.ico", seo.browser_icon, {"asset": "brand/favicon.ico"}, name="favicon"),
    path(
        "apple-touch-icon.png", seo.browser_icon, {"asset": "brand/icon-180.png"}, name="apple_icon"
    ),
    path(
        "apple-touch-icon-precomposed.png",
        seo.browser_icon,
        {"asset": "brand/icon-180.png"},
        name="apple_icon_precomposed",
    ),
    path("manifest.webmanifest", seo.manifest, name="manifest"),
    path("service-worker.js", seo.service_worker, name="service_worker"),
]
if settings.DEBUG and settings.APP_CONFIG.debug_toolbar:
    import debug_toolbar

    urlpatterns += [path("__debug__/", include(debug_toolbar.urls))]

handler400 = "apps.core.views.errors.bad_request"
handler403 = "apps.core.views.errors.forbidden"
handler404 = "apps.core.views.errors.not_found"
handler500 = "apps.core.views.errors.server_error"
admin.site.site_header = "DRD Finance Administration"
admin.site.site_title = "DRD Finance"
admin.site.index_title = "Administration"
