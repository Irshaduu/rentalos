"""The icon tag (ADR-0016): {% icon "house" %} writes one icon from the
sprite, static/icons/icons.svg. The icon is for the eye only: the word beside
it, or the control's label, carries the meaning, so a screen reader skips it.
"""

from django import template
from django.templatetags.static import static
from django.utils.html import format_html

register = template.Library()


@register.simple_tag
def icon(name):
    return format_html(
        '<svg class="icon" aria-hidden="true"><use href="{}#{}"></use></svg>',
        static("icons/icons.svg"),
        name,
    )
