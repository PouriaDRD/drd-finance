"""English presentation for finance direction filters; values stay canonical."""

from django.contrib import admin


class DirectionFilter(admin.SimpleListFilter):
    title = "Type"
    parameter_name = "type"

    def lookups(self, request, model_admin):
        return (("income", "Income"), ("expense", "Expense"))

    def queryset(self, request, queryset):
        if self.value() in {"income", "expense"}:
            return queryset.filter(type=self.value())
        return queryset
