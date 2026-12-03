"""User-scoped forms; all writes are delegated to domain services."""

from django import forms
from django.db.models import Q
from django.utils import timezone

from apps.core.formatting import jalali, parse_amount, parse_persian_date
from apps.core.money import format_amount
from apps.finance.enums import FinanceType
from apps.finance.models import CategoryModel


class CategoryForm(forms.Form):
    """Validate user-editable category properties only."""

    name = forms.CharField(label="نام", max_length=256)
    kind = forms.ChoiceField(label="نوع", choices=FinanceType.choices)
    description = forms.CharField(
        label="توضیحات", required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 3})
    )
    is_archived = forms.BooleanField(
        label="پنهان شدن",
        required=False,
        help_text="از فهرست انتخاب تراکنش جدید پنهان می‌شود؛ تراکنش‌های قبلی بدون تغییر باقی می‌مانند.",
    )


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
        max_length=25,
        widget=forms.TextInput(
            attrs={
                "inputmode": "numeric",
                "data-money": "",
                "placeholder": "0",
                "spellcheck": "false",
                "pattern": "(?:[0-9۰-۹٠-٩]+|[0-9۰-۹٠-٩]{1,3}(?:[,٬][0-9۰-۹٠-٩]{3})+)",
                "title": "فقط عدد صحیح به تومان",
                "dir": "ltr",
                "autocomplete": "off",
            }
        ),
    )
    date = forms.CharField(
        label="تاریخ",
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
        if instance is not None and instance.category_id is None:
            self.fields["category"].required = False
            self.fields["category"].empty_label = "فاقد دسته‌بندی"
            self.fields[
                "category"
            ].help_text = "در صورت انتخاب نکردن دسته‌بندی، نوع و علامت مبلغ قبلی حفظ می‌شود."
        self.initial.setdefault("date", jalali(timezone.localdate()))
        if instance:
            self.initial.update(
                category=instance.category_id,
                amount=format_amount(abs(instance.amount)),
                date=jalali(instance.date),
                description=instance.description,
            )

    def clean_amount(self):
        return parse_amount(self.cleaned_data["amount"])

    def clean_date(self):
        return parse_persian_date(self.cleaned_data["date"])
