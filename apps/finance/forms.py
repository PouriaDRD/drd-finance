"""User-scoped forms; all writes are delegated to domain services."""

import jdatetime
from django import forms
from django.db.models import Q
from django.utils import timezone

from apps.core.formatting import jalali, parse_amount, parse_persian_date
from apps.finance.enums import FinanceType
from apps.finance.models import CategoryModel


class CategoryForm(forms.Form):
    """Validate user-editable category properties only."""

    name = forms.CharField(label="نام", max_length=256)
    kind = forms.ChoiceField(label="نوع", choices=FinanceType.choices)
    description = forms.CharField(
        label="توضیحات", required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 3})
    )
    is_archived = forms.BooleanField(label="آرشیو", required=False)


class CategorySelect(forms.Select):
    """Expose only the type of the already owner-scoped choice for display."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        if getattr(value, "instance", None) is not None:
            option["attrs"]["data-kind"] = value.instance.type
        return option


class TransactionForm(forms.Form):
    """Accept normalized integer tomans and a Solar Hijri calendar date."""

    category = forms.ModelChoiceField(
        label="دسته‌بندی", queryset=CategoryModel.objects.none(), widget=CategorySelect
    )
    amount = forms.CharField(
        label="مبلغ (تومان)",
        max_length=30,
        widget=forms.TextInput(
            attrs={"inputmode": "numeric", "data-money": "", "dir": "ltr", "autocomplete": "off"}
        ),
    )
    date = forms.CharField(
        label="تاریخ شمسی",
        max_length=10,
        widget=forms.TextInput(
            attrs={
                "data-jalali": "",
                "placeholder": "1405/09/12",
                "dir": "ltr",
                "autocomplete": "off",
            }
        ),
    )
    description = forms.CharField(
        label="توضیحات", required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 3})
    )

    def __init__(self, *args, user, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = CategoryModel.objects.filter(user=user).filter(
            Q(is_archived=False) | Q(pk=getattr(instance, "category_id", None))
        )
        current = jdatetime.date.fromgregorian(date=timezone.localdate())
        leap_years = []
        for year in range(1400, current.year + 1):
            try:
                jdatetime.date(year, 12, 30)
            except ValueError:
                continue
            leap_years.append(str(year))
        self.fields["date"].widget.attrs["data-leap-years"] = ",".join(leap_years)
        self.initial.setdefault("date", jalali(timezone.localdate()))
        if instance:
            self.initial.update(
                category=instance.category_id,
                amount=abs(instance.amount),
                date=jalali(instance.date),
                description=instance.description,
            )

    def clean_amount(self):
        return parse_amount(self.cleaned_data["amount"])

    def clean_date(self):
        return parse_persian_date(self.cleaned_data["date"])
