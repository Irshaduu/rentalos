"""The menu of the person who is signed in, for the frame (templates/app.html)."""

from django import template

from apps.users.menu import menu_of

register = template.Library()


@register.simple_tag(takes_context=True)
def app_menu(context):
    return menu_of(context["request"])
