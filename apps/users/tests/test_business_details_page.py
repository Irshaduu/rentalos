"""The page Business details (docs/rules/papers.md, PAPER-16). Its rules are tested at the service
(test_business_details.py). Here: the page, with htmx and without.
"""

import re

import pytest
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.businesses.tests.factories import BusinessFactory
from apps.core.tests.page_reader import boxes_of
from apps.core.tests.photos import file_of, photo_file, picture_in, two_colours
from apps.users.models import BusinessDetails
from apps.users.selectors import details_of
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

PAGE = "/business-details/"
WITH_HTMX = {"HX-Request": "true"}

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner(client):
    member = MembershipFactory(
        owner=True, user__first_name="Ramesh", business=BusinessFactory(name="Sample Rentals")
    )
    client.force_login(member.user)
    return member


@pytest.fixture
def details(owner):
    """Details that are filled in already."""
    return BusinessDetailsFactory(business=owner.business, made_by=owner.user)


def boxes(client):
    """What the open page would send back untouched."""
    return boxes_of(client.get(PAGE).text, "business-details")


def notices(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def test_paper_17_before_the_first_save_the_page_says_so_and_holds_the_name(client, owner):
    html = client.get(PAGE).text

    assert "Not filled in yet" in html
    sent = boxes_of(html, "business-details")
    assert sent["name"] == "Sample Rentals"
    assert sent["address"] == ""
    # Nothing to take away.
    assert "Print no logo" not in html


def test_paper_16_the_owner_fills_them_in_and_the_page_says_who_did(client, owner):
    typed = {
        "address": "12 Market Road\r\nSample Town",
        "phone": "90000 00001",
        "how_to_pay": "UPI: sample@bank",
        "logo": file_of(two_colours(200, 80), "PNG", "logo.png"),
    }

    response = client.post(PAGE, boxes(client) | typed)

    assert response.url == PAGE
    assert notices(response) == ["Saved. New papers print these details."]
    saved = details_of(owner.business)
    assert (saved.name, saved.address) == ("Sample Rentals", "12 Market Road\nSample Town")
    assert (saved.phone, saved.how_to_pay) == ("+919000000001", "UPI: sample@bank")
    assert picture_in(saved.logo).size == (200, 80)
    html = client.get(PAGE).text
    assert "Saved by Ramesh, " in html
    assert reverse("users:logo", args=[saved.pk]) in html


def test_paper_16_an_untouched_form_changes_nothing_and_says_so(client, owner, details):
    response = client.post(PAGE, boxes(client))

    assert notices(response) == ["Nothing changed, so nothing was saved."]
    assert details_of(owner.business) == details


def test_paper_16_two_owners_with_the_page_open_never_undo_each_others_work(client, owner, details):
    first, second = boxes(client), boxes(client)

    client.post(PAGE, first | {"address": "1 New Road"})
    client.post(PAGE, second | {"bill_note": "Come again."})

    saved = details_of(owner.business)
    assert (saved.address, saved.bill_note) == ("1 New Road", "Come again.")
    assert (saved.name, saved.phone) == (details.name, details.phone)
    assert BusinessDetails.objects.for_business(owner.business).count() == 3


def test_paper_18_a_tick_takes_the_logo_away(client, owner, details):
    client.post(PAGE, boxes(client) | {"no_logo": "on"})

    assert not details_of(owner.business).logo
    assert "Print no logo" not in client.get(PAGE).text


def test_paper_18_a_new_logo_wins_over_the_tick(client, owner, details):
    new = file_of(two_colours(100, 80), "PNG", "logo.png")

    client.post(PAGE, boxes(client) | {"no_logo": "on", "logo": new})

    assert picture_in(details_of(owner.business).logo).size == (100, 80)


def test_paper_18_a_file_that_is_no_logo_is_refused_in_words_about_a_logo(
    client, owner, details, monkeypatch
):
    def said_about(file):
        response = client.post(PAGE, boxes(client) | {"logo": file})
        assert response.status_code == 422
        error = re.search(r'id="id_logo_error">.*?<span>(.*?)</span>', response.text, re.S)
        return error.group(1)

    no_logo = "This file is not a logo we can open. Choose a PNG or JPEG file."
    assert said_about(SimpleUploadedFile("logo.png", b"Not a logo.")) == no_logo
    assert said_about(SimpleUploadedFile("logo.png", b"")) == no_logo
    monkeypatch.setattr("apps.core.pictures.MAX_PIXELS", 100)
    assert said_about(photo_file()).startswith("This logo is over 16 million pixels.")
    monkeypatch.setattr("apps.core.pictures.MAX_FILE_BYTES", 10)
    assert said_about(photo_file()).startswith("This logo is over 10 MB.")
    assert details_of(owner.business) == details


def test_a_refused_form_keeps_what_was_typed_and_asks_for_the_logo_again(client, owner, details):
    typed = {"phone": "12", "bill_note": "Come again.", "logo": photo_file()}

    refused = client.post(PAGE, boxes(client) | typed, headers=WITH_HTMX)

    assert refused.status_code == 422
    # Only the form, for its own place on the page.
    assert "<html" not in refused.text
    sent = boxes_of(refused.text, "business-details")
    assert (sent["phone"], sent["bill_note"]) == ("12", "Come again.")
    # It still knows what it was opened with, so the next save saves both changes.
    assert sent["initial-phone"] == "90000 00001"
    assert "Choose the logo again" in refused.text
    phone = re.search(r'<input[^>]*name="phone"[^>]*>', refused.text).group()
    assert "autofocus" in phone
    assert details_of(owner.business) == details


def test_a_refused_form_with_no_logo_asks_for_none(client, owner, details):
    refused = client.post(PAGE, boxes(client) | {"name": " "})

    assert "Type the name of the business." in refused.text
    # Without htmx the whole page comes back.
    assert "<html" in refused.text
    assert "Choose the logo again" not in refused.text


def test_a_save_with_htmx_sends_the_whole_page_on(client, owner, details):
    response = client.post(PAGE, boxes(client) | {"name": "New Name"}, headers=WITH_HTMX)

    assert (response.status_code, response["HX-Redirect"]) == (204, PAGE)


def test_what_was_typed_is_shown_never_read_as_html(client, owner):
    text = '<script>alert("1")</script>'
    BusinessDetailsFactory(business=owner.business, name=text, address=text, made_by=owner.user)

    assert text not in client.get(PAGE).text


def test_paper_18_every_role_gets_the_logo_as_a_png_the_browser_does_not_keep(client, details):
    client.force_login(MembershipFactory(business=details.business).user)

    response = client.get(reverse("users:logo", args=[details.pk]))

    assert response["Content-Type"] == "image/png"
    assert response.content == details.logo
    assert "no-store" in response["Cache-Control"]
