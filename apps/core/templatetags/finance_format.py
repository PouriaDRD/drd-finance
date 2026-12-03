"""Presentation filters backed by the central formatting module."""

from django import template

from apps.core.formatting import jalali, toman

register = template.Library()
register.filter("toman", toman)
register.filter("jalali", jalali)
