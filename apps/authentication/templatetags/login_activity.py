"""Present recorded metadata without exposing raw user agents or inventing IPs."""

from django import template

from apps.core.security.client_info import user_agent_metadata

register = template.Library()


def label(row, field):
    def value(name):
        return row.get(name) if isinstance(row, dict) else getattr(row, name, None)

    return value(field) or user_agent_metadata(value("user_agent")).get(field) or "ثبت نشده"


@register.filter
def browser_label(row):
    return label(row, "browser")


@register.filter
def os_label(row):
    return label(row, "operating_system")


@register.filter
def device_label(row):
    return {"Desktop": "کامپیوتر", "Mobile": "موبایل", "Tablet": "تبلت"}.get(
        value := label(row, "device"), value
    )
