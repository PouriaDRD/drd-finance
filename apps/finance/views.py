"""Thin authenticated views for categories, transactions and reports."""

import jdatetime
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from apps.core.formatting import english_digits
from apps.finance.forms import CategoryForm, TransactionForm
from apps.finance.models import CategoryModel
from apps.finance.repositories.transaction import owned_transactions
from apps.finance.selectors.reporting import grouped_summary, period_summary
from apps.finance.selectors.breakdown import category_sections
from apps.finance.services.category import save_category
from apps.finance.services.transaction import (
    create_transaction,
    delete_transaction,
    update_transaction,
)

MONTHS = (
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
)


def selected_period(request):
    """Parse bounded reporting periods consistently across reports and exports."""
    current = jdatetime.date.fromgregorian(date=timezone.localdate())
    try:
        year = int(english_digits(request.GET.get("year", current.year)))
        month = int(english_digits(request.GET.get("month", current.month)))
    except ValueError:
        year, month = current.year, current.month
    if not 1400 <= year <= current.year or not 1 <= month <= 12:
        year, month = current.year, current.month
    return year, month


@login_required
@require_safe
def categories(request):
    """List only the signed-in user's categories."""
    rows = CategoryModel.objects.filter(user=request.user)
    return render(
        request,
        "finance/categories.html",
        {"rows": Paginator(rows, 30).get_page(request.GET.get("page"))},
    )


@login_required
@require_http_methods(["GET", "POST"])
def category_form(request, pk=None):
    """Create or modify one owned category without changing historical direction."""
    instance = get_object_or_404(CategoryModel, pk=pk, user=request.user) if pk else None
    initial = (
        {
            "name": instance.name,
            "kind": instance.type,
            "description": instance.description,
            "is_archived": instance.is_archived,
        }
        if instance
        else {}
    )
    form = CategoryForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            save_category(user=request.user, category_id=pk, **form.cleaned_data)
        except (ValidationError, IntegrityError):
            form.add_error(None, "ذخیره دسته‌بندی ممکن نیست؛ نام یا نوع را بررسی کنید.")
        else:
            messages.success(request, "دسته‌بندی ذخیره شد.")
            return redirect("categories")
    return render(
        request, "finance/form.html", {"form": form, "heading": "دسته‌بندی", "back": "categories"}
    )


@login_required
@require_safe
def transactions(request):
    """List transactions for the selected Solar Hijri month, with bounded search."""
    year, month = selected_period(request)
    rows = owned_transactions(request.user).filter(year=year, month=month)
    search = request.GET.get("q", "").strip()[:100]
    if search:
        rows = rows.filter(description__icontains=search)
    return render(
        request,
        "finance/transactions.html",
        {
            "rows": Paginator(rows, 30).get_page(request.GET.get("page")),
            "year": year,
            "month": month,
            "months": enumerate(MONTHS, 1),
            "q": search,
            "summary": period_summary(request.user, year=year, month=month),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def transaction_form(request, pk=None):
    """Validate ownership before editing and use canonical signed-amount services."""
    instance = get_object_or_404(owned_transactions(request.user), pk=pk) if pk else None
    form = TransactionForm(
        request.POST if request.method == "POST" else None, user=request.user, instance=instance
    )
    if request.method == "POST" and form.is_valid():
        values = form.cleaned_data.copy()
        category = values.pop("category")
        try:
            if pk:
                update_transaction(
                    user=request.user,
                    transaction_id=pk,
                    category_id=category.pk if category else None,
                    **values,
                )
            else:
                create_transaction(user=request.user, category_id=category.pk, **values)
        except (ValidationError, IntegrityError, CategoryModel.DoesNotExist):
            form.add_error(None, "ثبت تراکنش ممکن نیست؛ مبلغ، تاریخ و دسته‌بندی را بررسی کنید.")
        else:
            messages.success(request, "تراکنش ذخیره شد.")
            return redirect(
                f"/panel/finance/transactions/?year={jdatetime.date.fromgregorian(date=values['date']).year}&month={jdatetime.date.fromgregorian(date=values['date']).month}"
            )
    return render(
        request, "finance/form.html", {"form": form, "heading": "تراکنش", "back": "transactions"}
    )


@login_required
@require_http_methods(["GET", "POST"])
def transaction_delete(request, pk):
    """Require a confirmation form and POST for destructive operations."""
    row = get_object_or_404(owned_transactions(request.user), pk=pk)
    if request.method == "POST":
        delete_transaction(user=request.user, transaction_id=pk)
        messages.success(request, "تراکنش حذف شد.")
        return redirect(f"{reverse('transactions')}?year={row.year}&month={row.month}")
    return render(request, "finance/delete.html", {"row": row})


@login_required
@require_safe
def reports(request):
    """Render monthly or annual reporting from the canonical selector."""
    year, month = selected_period(request)
    yearly = request.GET.get("period") == "year"
    summary = period_summary(request.user, year=year, month=None if yearly else month)
    grouped = grouped_summary(request.user, year=year, by="month") if yearly else []
    by_month = {row["month"]: row for row in grouped}
    zero = {"income": 0, "expense": 0, "balance": 0, "count": 0}
    rows = (
        [{"label": label, **by_month.get(i, zero)} for i, label in enumerate(MONTHS, 1)]
        if yearly
        else []
    )
    categories = (
        []
        if yearly
        else grouped_summary(
            request.user, year=year, month=month, by="category__name", split_direction=True
        )
    )
    daily = [] if yearly else grouped_summary(request.user, year=year, month=month, by="date")
    scale = max([1, *(max(row["income"], row["expense"]) for row in rows + daily)])
    return render(
        request,
        "finance/reports.html",
        {
            "year": year,
            "month": month,
            "months": enumerate(MONTHS, 1),
            "summary": summary,
            "rows": rows,
            "yearly": yearly,
            "categories": categories,
            "category_sections": category_sections(categories, summary) if not yearly else [],
            "daily": daily,
            "scale": scale,
        },
    )
