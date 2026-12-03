"""All operational URLs are mounted beneath the configured admin prefix."""

from django.contrib import admin
from django.urls import path

from . import views

app_name = "operations"
urlpatterns = [
    path("", admin.site.admin_view(views.center), name="center"),
    path("submit/", admin.site.admin_view(views.submit), name="submit"),
    path("logs/", admin.site.admin_view(views.logs), name="logs"),
    path("jobs/<uuid:job_id>/cancel/", admin.site.admin_view(views.cancel), name="cancel"),
    path(
        "backups/<uuid:backup_id>/download/", admin.site.admin_view(views.download), name="download"
    ),
]
