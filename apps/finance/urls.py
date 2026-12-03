"""Named finance routes; access control remains in the view/service layers."""

from django.urls import path

from . import views
from .bulk_views import bulk
from .exports import export_center, export_month, export_template
from .import_views import import_file

urlpatterns = [
    path("categories/", views.categories, name="categories"),
    path("categories/bulk/", bulk, {"resource": "categories"}, name="category_bulk"),
    path("transactions/bulk/", bulk, {"resource": "transactions"}, name="transaction_bulk"),
    path("categories/new/", views.category_form, name="category_new"),
    path("categories/<uuid:pk>/edit/", views.category_form, name="category_edit"),
    path("transactions/", views.transactions, name="transactions"),
    path("transactions/new/", views.transaction_form, name="transaction_new"),
    path("transactions/<uuid:pk>/edit/", views.transaction_form, name="transaction_edit"),
    path("transactions/<uuid:pk>/delete/", views.transaction_delete, name="transaction_delete"),
    path("import/", import_file, name="import_file"),
    path("reports/", views.reports, name="reports"),
    path("export/", export_center, name="export_center"),
    path("export/template/", export_template, name="export_template"),
    path("export/<str:kind>/", export_month, name="export_month"),
]
