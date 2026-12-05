"""Presentation filters backed by the central formatting module."""

from django import template

from apps.core.formatting import jalali, toman, toman_number

register = template.Library()
register.filter("toman", toman)
register.filter("toman_number", toman_number)
register.filter("jalali", jalali)
