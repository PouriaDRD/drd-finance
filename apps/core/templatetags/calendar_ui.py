"""Expose calendar geometry with ordinary Django attribute escaping."""

from django import template

from apps.core.calendar import calendar_config

register = template.Library()
register.simple_tag(calendar_config, name="calendar_config")
