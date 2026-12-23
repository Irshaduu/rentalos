"""A phone number as people read it: {{ customer.phone|phone }} (apps/core/phones.py)."""

from django import template

from apps.core.phones import shown_phone

register = template.Library()

register.filter("phone", shown_phone)
