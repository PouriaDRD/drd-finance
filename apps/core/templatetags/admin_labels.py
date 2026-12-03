"""Presentation-only labels for existing admin models and permissions."""

from django import template

register = template.Library()

LABELS = {
    "usermodel": "Users",
    "loginhistorymodel": "Login Histories",
    "categorymodel": "Categories",
    "transactionmodel": "Transactions",
}


@register.filter
def admin_display_name(model):
    """Rename only the four known models; preserve Django's other labels."""
    return LABELS.get(model.get("object_name", "").lower(), model.get("name", ""))
