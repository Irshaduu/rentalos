"""Reads a page as a browser would, for the tests of pages."""

import re
from html import unescape

from django.contrib.messages import get_messages


def words(html):
    """The words as a person reads them, with no tags."""
    return unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def main_of(html):
    """A page without the frame around it."""
    return html[html.index("<main") : html.index("</main>")]


def without_random_digits(html):
    """A page without the digits that stand there by chance: in the keys of its records, and in the
    names that the factories give, like Sample Events 180. So a test that looks for a figure which
    must not be there never finds one of those."""
    names = "Sample Events|Sample Hall|Sample Rentals|Person|Category|Item"
    key = r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    return re.sub(key, "", re.sub(rf"\b({names}) \d+", r"\1", html))


def notices(response):
    """What the answer says on the next page: that it was saved, or why not."""
    return [str(message) for message in get_messages(response.wsgi_request)]


def paper_in(html):
    """The paper alone, without the page around it."""
    return html[html.index('<article class="paper"') : html.index("</article>")]


def boxes_of(html, form_id):
    """What this form would send back untouched, its hidden boxes included. So a page test sends
    what the page really holds, and a box missing from the page is never sent by accident."""
    form = re.search(rf'<form[^>]*\bid="{form_id}".*?</form>', html, re.S).group()
    sent = {}
    for box in re.findall(r"<input[^>]*>", form):
        name = re.search(r'\bname="([^"]*)"', box).group(1)
        value = re.search(r'\bvalue="([^"]*)"', box)
        # A file box is sent empty, and one that is not picked or not ticked is not sent.
        is_picked = re.search(r'type="(radio|checkbox)"', box)
        is_left_out = is_picked and " checked" not in box
        if not is_left_out and 'type="file"' not in box:
            # A ticked box that names no value is sent as "on".
            sent[name] = unescape(value.group(1)) if value else "on" if is_picked else ""
    # A browser leaves out the line end that stands first in a tall box.
    for name, text in re.findall(
        r'<textarea[^>]*name="([^"]*)"[^>]*>\n?(.*?)</textarea>', form, re.S
    ):
        sent[name] = unescape(text)
    return sent
