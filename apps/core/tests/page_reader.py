"""Reads a page as a browser would, for the tests of pages."""

import re
from html import unescape


def boxes_of(html, form_id):
    """What this form would send back untouched, its hidden boxes included. So a page test sends
    what the page really holds, and a box missing from the page is never sent by accident."""
    form = re.search(rf'<form[^>]*\bid="{form_id}".*?</form>', html, re.S).group()
    sent = {}
    for box in re.findall(r"<input[^>]*>", form):
        name = re.search(r'\bname="([^"]*)"', box).group(1)
        value = re.search(r'\bvalue="([^"]*)"', box)
        if 'type="radio"' not in box or " checked" in box:
            sent[name] = unescape(value.group(1)) if value else ""
    return sent
