"""English presentation for finance direction filters; values stay canonical."""

from datetime import timedelta

import jdatetime
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.core.formatting import parse_persian_date


class DirectionFilter(admin.SimpleListFilter):
    title = "Type"
    parameter_name = "type"

    def lookups(self, request, model_admin):
        return (("income", "Income"), ("expense", "Expense"))

    def queryset(self, request, queryset):
        if self.value() in {"income", "expense"}:
            return queryset.filter(type=self.value())
        return queryset


class CalendarDateFilter(admin.SimpleListFilter):
    """Use the shared calendar for exact dates and calendar-based shortcuts."""

    title = "Date"
    template = "admin/calendar_filter.html"
    lookup_field = "date"

    def __init__(self, request, params, model, model_admin):
        super().__init__(request, params, model, model_admin)
        self.preserved_params = tuple(
            (key, value)
            for key, values in request.GET.lists()
            if key not in {self.parameter_name, "p"}
            for value in values
        )

    def lookups(self, request, model_admin):
        return (
            ("today", "Today"),
            ("past7", "Past 7 days"),
            ("month", "This month"),
            ("year", "This year"),
        )

    def date_value(self):
        value = self.value() or ""
        return value if "/" in value else ""

    def queryset(self, request, queryset):
        value = self.value()
        if not value:
            return queryset
        today = timezone.localdate()
        current = jdatetime.date.fromgregorian(date=today)
        starts = {
            "today": today,
            "past7": today - timedelta(days=6),
            "month": jdatetime.date(current.year, current.month, 1).togregorian(),
            "year": jdatetime.date(current.year, 1, 1).togregorian(),
        }
        if value in starts:
            return queryset.filter(
                **{
                    f"{self.lookup_field}__gte": starts[value],
                    f"{self.lookup_field}__lte": today,
                }
            )
        try:
            selected = parse_persian_date(value)
        except ValidationError:
            return queryset.none()
        return queryset.filter(**{self.lookup_field: selected})


class TransactionDateFilter(CalendarDateFilter):
    """Filter financial records by their transaction date."""

    parameter_name = "transaction_date"


class CreatedDateFilter(CalendarDateFilter):
    """Filter authentication history using the configured local date."""

    parameter_name = "created_date"
    lookup_field = "created_at__date"
