"""Answers to htmx (apps/core/htmx.py)."""

import pytest
from django.http import HttpResponse

from apps.core import htmx

FROM_HTMX = {"HX-Request": "true"}


def test_a_plain_ask_gets_the_whole_page(rf):
    assert not htmx.asks_for_a_part(rf.get("/users/"))


def test_an_ask_from_inside_a_page_gets_a_part(rf):
    assert htmx.asks_for_a_part(rf.get("/users/", headers=FROM_HTMX))


def test_htmx_showing_a_page_again_after_back_gets_the_whole_page(rf):
    request = rf.get("/users/", headers={**FROM_HTMX, "HX-History-Restore-Request": "true"})

    assert not htmx.asks_for_a_part(request)


def test_the_whole_page_goes_on_with_a_redirect(rf):
    response = htmx.whole_page_to(rf.post("/users/"), "/next/")

    assert (response.status_code, response.url) == (302, "/next/")


def test_an_ask_from_inside_a_page_sends_the_whole_page_on(rf):
    response = htmx.whole_page_to(rf.post("/users/", headers=FROM_HTMX), "/next/")

    # A 204 holds nothing, so no part of the page can show the next one.
    assert (response.status_code, response["HX-Redirect"]) == (204, "/next/")
    assert response.content == b""


@pytest.mark.parametrize(
    ("headers", "template", "alone"), [({}, "a.html", False), (FROM_HTMX, "a.html#box", True)]
)
def test_a_box_is_a_page_of_its_own_or_the_part_htmx_asks_for(
    rf, monkeypatch, headers, template, alone
):
    asked = []

    def render(request, name, context, status):
        asked.append((name, context, status))
        return HttpResponse()

    monkeypatch.setattr(htmx, "render", render)

    htmx.render_box(rf.get("/users/", headers=headers), "a.html", {"a": 1}, 422)

    # Alone, it shows the notices itself.
    assert asked == [(template, {"a": 1, "alone": alone}, 422)]
