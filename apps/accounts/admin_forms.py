"""Validated forms for privileged account administration."""

from django import forms
from django.contrib.auth.forms import UserCreationForm

from apps.accounts.models import UserModel


class NormalizedEmailMixin:
    """Use the same canonical email identity as public registration."""

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if UserModel.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class AccountChangeForm(NormalizedEmailMixin, forms.ModelForm):
    """Never accept a password or direct permission flags as editable fields."""

    class Meta:
        model = UserModel
        fields = ("email", "name", "email_verified", "referred_by", "role", "status")


class AccountCreateForm(NormalizedEmailMixin, UserCreationForm):
    """Use Django's password confirmation, validation and hashing."""

    class Meta:
        model = UserModel
        fields = ("email", "name", "email_verified", "referred_by", "role", "status")
