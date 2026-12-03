"""Authentication forms using Django's password validation."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from apps.accounts.models import UserModel


class LoginForm(AuthenticationForm):
    """Normalize email input to match the canonical identity."""

    username = forms.EmailField(label="ایمیل")

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()


class RegisterForm(UserCreationForm):
    """Create a new account with a validated password."""

    class Meta:
        model = UserModel
        fields = ("email", "name")
        labels = {"email": "ایمیل", "name": "نام"}

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if UserModel.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("این ایمیل قبلاً ثبت شده است.")
        return email
