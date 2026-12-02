from django import template

from writer.html_utils import content_to_html

register = template.Library()


@register.filter
def get(dictionary, key):
    """Look up a key in a dictionary. Usage: {{ mydict|get:key }}"""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.filter
def content_html(value):
    """Render plain text or simple HTML safely for display."""
    return content_to_html(value or "")
