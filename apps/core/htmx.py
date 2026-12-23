"""Answers to htmx (ADR-0011): a box over its page, or the whole page. No business rules."""

from django.http import HttpResponse
from django.shortcuts import redirect, render


def asks_for_a_part(request):
    """Whether htmx asks for only a part of this page, like a box to open over the page. Its
    own ask to show a page again after Back gets the whole page."""
    return (
        request.headers.get("HX-Request") == "true"
        and "HX-History-Restore-Request" not in request.headers
    )


def whole_page_to(request, address):
    """Sends the whole page to this address, whoever asks, so an ask from inside a page never
    gets the next page as a part of this one."""
    if request.headers.get("HX-Request") != "true":
        return redirect(address)
    response = HttpResponse(status=204)
    response["HX-Redirect"] = address
    return response


def render_box(request, template, context, status=200):
    """A box (docs/DESIGN.md, Boxes). htmx gets the template's partial named "box" alone, to open
    over the page. Its own address, with no script or from a link, gets the same box as a page
    (templates/box_page.html)."""
    alone = asks_for_a_part(request)
    part = "#box" if alone else ""
    # A box alone shows the notices itself (components/box_head.html). On a page, the frame does.
    return render(request, f"{template}{part}", {**context, "alone": alone}, status=status)
