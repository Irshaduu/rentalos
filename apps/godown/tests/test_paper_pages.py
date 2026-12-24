"""The pages of the Loading Sheet and the delivery list, their files and their doors
(docs/SCREENS.md; docs/rules/godown.md, papers.md and roles.md). What stands on the
papers: test_loading_sheet.py.

It is Saturday 12 December 2026, 10 in the morning.
"""

import re
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Status
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import NOW, at
from apps.bookings.tests.factories import move_to
from apps.core.tests.page_reader import without_made_up_names
from apps.godown.models import SheetPrint
from apps.godown.selectors import old_sheets
from apps.godown.services import print_sheet
from apps.godown.tests.test_godown_pages import (
    FOUNTAIN,
    GODOWN_WORK,
    IN_A_BOX,
    box_of,
    main_of,
    page_of,
    words,
)
from apps.users.models import Role
from apps.users.tests.factories import BusinessDetailsFactory

NOT_RIGHT = "The Loading Sheet is not right any more."

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def dish(yard):
    return yard.item(20, name="Dish", rent=Decimal("180.00"))


@pytest.fixture
def booking(yard, dish):
    yard.customer.name = "Pearl Events"
    yard.customer.save()
    return yard.trip({dish: 8}, at(12, 14), at(14, 11), borrowed={uuid.uuid7(): FOUNTAIN})


def sheet_of(booking):
    return reverse("godown:loading_sheet", args=[booking.pk])


def list_of(booking):
    return reverse("godown:delivery_list", args=[booking.pk])


def print_address(client, booking):
    """Where the buttons of the sheet's page send."""
    return re.search(r'action="([^"]+/print/)"', client.get(sheet_of(booking)).text)[1]


def prints(yard):
    return list(SheetPrint.objects.for_business(yard.business).order_by("made_at", "pk"))


def an_old_sheet(yard, dish, booking):
    print_sheet(*yard.place, booking.pk, uuid.uuid7(), yard.person, now=NOW)
    yard.change(booking, pieces={dish.pk: Edit(8, 9)})


# ---------------------------------------------------------------------------
# The Loading Sheet


def test_godown_5_a_look_at_the_sheet_is_no_print_and_a_tap_is_one(
    client, signed_in, yard, booking
):
    user = signed_in()

    page = client.get(sheet_of(booking))
    assert f"Loading Sheet Pearl Events, booking {booking.number}" in words(page.text)
    assert prints(yard) == []

    file = client.post(print_address(client, booking), follow=True)

    (one,) = prints(yard)
    assert (one.made_by, one.copy) == (user, 1)
    assert file["Content-Type"] == "application/pdf"
    # PAPER-7: what it is, its number and whose it is.
    name = f'filename="Pearl Events Loading Sheet {booking.number}.pdf"'
    assert file["Content-Disposition"] == f"inline; {name}"
    said = words(main_of(client, sheet_of(booking)))
    assert f"{user.shown_name()} printed it on Sat 12 Dec, 10:00 AM. Nothing on it changed" in said


def test_paper_6_download_keeps_the_file(client, signed_in, yard, booking):
    signed_in()

    file = client.post(print_address(client, booking) + "?download", follow=True)

    assert file["Content-Disposition"].startswith("attachment; ")
    assert len(prints(yard)) == 1


def test_godown_5_print_and_then_download_are_two_prints(client, signed_in, yard, booking):
    """Each button of the page has a key of its own, so this holds with no script too."""
    signed_in()
    html = client.get(sheet_of(booking)).text
    (download,) = re.findall(r'formaction="([^"]+)"', html)

    client.post(re.search(r'action="([^"]+/print/)"', html)[1])
    client.post(download)

    assert len(prints(yard)) == 2


def test_godown_5_an_open_page_never_gives_an_older_copy(client, signed_in, yard, dish, booking):
    """The sheet changed, was printed as Copy 2, and was changed back."""
    signed_in()
    address = print_address(client, booking)
    client.post(address)
    first = reverse("godown:sheet_file", args=[prints(yard)[0].pk])
    for before, now in ((8, 9), (9, 8)):
        yard.change(booking, pieces={dish.pk: Edit(before, now)})
        file = client.post(address, follow=True)

    assert "Copy 3.pdf" in file["Content-Disposition"]
    assert sorted(one.copy for one in prints(yard)) == [1, 2, 3]
    assert client.get(first).url == sheet_of(booking)


def test_paper_3_a_print_keeps_the_details_of_its_time(client, signed_in, monkeypatch, booking):
    user = signed_in()
    now = {"business": booking.business, "made_by": user}
    BusinessDetailsFactory(**now, name="Old Name", logo=b"", made_at=NOW - timedelta(days=1))
    address, seen = print_address(client, booking), []
    monkeypatch.setattr(
        "apps.godown.views.pdf_answer",
        lambda request, paper, context, files: seen.append(context) or HttpResponse(),
    )
    file = client.post(address).url
    BusinessDetailsFactory(**now, name="New Name", logo=b"", made_at=NOW + timedelta(minutes=1))

    client.get(file)

    assert [context["details"].name for context in seen] == ["Old Name"]


def test_godown_5_the_browsers_own_print_says_to_use_the_button(client, signed_in, booking):
    """It keeps no print. The line comes out in the place of the paper (static/css/paper.css)."""
    signed_in()

    html = client.get(sheet_of(booking)).text

    line = '<p class="paper-instead">Print the Loading Sheet with the Print button on its page.'
    assert line in html
    # The rule of the stylesheet counts on this order.
    assert html.index(line) < html.index('class="paper-frame"')


def test_paper_1_the_page_and_the_file_show_one_paper(
    client, signed_in, monkeypatch, yard, booking
):
    signed_in()
    files = []

    def keep(request, paper, context, files_it_reads):
        files.append(render_to_string("paper.html", {**context, "paper": paper}))
        return HttpResponse()

    monkeypatch.setattr("apps.godown.views.pdf_answer", keep)
    pages = [client.get(sheet_of(booking)).text]
    client.post(print_address(client, booking), follow=True)
    yard.leaves(booking)
    pages.append(client.get(list_of(booking)).text)
    client.get(reverse("godown:delivery_file", args=[booking.pk]))

    assert [paper_in(page) for page in pages] == [paper_in(file) for file in files]
    assert ["Loading Sheet" in paper_in(pages[0]), "Delivery list" in paper_in(pages[1])] == [
        True
    ] * 2


def paper_in(html):
    return html[html.index('<article class="paper"') : html.index("</article>")]


def test_paper_7_a_new_print_and_a_second_trip_have_their_own_names(
    client, signed_in, yard, dish, booking
):
    signed_in()
    an_old_sheet(yard, dish, booking)

    second = client.post(print_address(client, booking), follow=True)
    yard.leaves(booking)
    yard.change(booking, pieces={dish.pk: Edit(9, 12)})
    trip = client.post(print_address(client, booking), follow=True)

    number = booking.number
    assert f"Loading Sheet {number} Copy 2.pdf" in second["Content-Disposition"]
    assert f"Loading Sheet {number} Trip 2.pdf" in trip["Content-Disposition"]


def test_a_print_whose_sheet_changed_is_not_made_again(client, signed_in, yard, dish, booking):
    """An open tab that is loaded again would show the new pieces under the old time."""
    signed_in()
    print_sheet(*yard.place, booking.pk, uuid.uuid7(), yard.person, now=NOW)
    file = reverse("godown:sheet_file", args=[prints(yard)[0].pk])
    assert client.get(file)["Content-Type"] == "application/pdf"

    yard.change(booking, pieces={dish.pk: Edit(8, 9)})
    again = client.get(file, follow=True)
    assert again.redirect_chain == [(sheet_of(booking), 302)]
    assert NOT_RIGHT in again.text
    assert "Print it again, as Copy 2." in words(again.text)

    yard.leaves(booking)
    gone = client.get(file, follow=True)
    assert gone.redirect_chain[-1][0] == page_of(booking)


def test_a_booking_with_nothing_to_load_has_no_sheet_page(client, signed_in, yard, dish, booking):
    signed_in()
    address = print_address(client, booking)
    assert client.get(list_of(booking)).url == page_of(booking)
    assert client.get(reverse("godown:delivery_file", args=[booking.pk])).url == list_of(booking)
    yard.leaves(booking)
    estimate = yard.make({dish: 1})

    for one in (booking, estimate):
        assert client.get(sheet_of(one)).url == page_of(one)
    # A tap on a page that was open meanwhile.
    late = client.post(address, follow=True)
    assert late.redirect_chain[-1][0] == page_of(booking)
    assert prints(yard) == []


# ---------------------------------------------------------------------------
# Where it is said, and the doors


def test_godown_5_the_booking_the_timetable_and_mark_out_say_it(
    client, signed_in, yard, dish, booking
):
    signed_in()
    godown = reverse("godown:godown")
    quiet = [client.get(page).text for page in (page_of(booking), godown, box_of(booking))]
    an_old_sheet(yard, dish, booking)

    page = words(main_of(client, page_of(booking)))
    box = client.get(box_of(booking), headers=IN_A_BOX).text
    timetable = main_of(client, godown)

    for text in quiet:
        assert NOT_RIGHT not in text
        assert "Print the Loading Sheet again" not in text
    said = (
        f"{NOT_RIGHT} Something on it changed after it was printed on Sat 12 Dec, 10:00 AM. "
        "Print it again, as Copy 2."
    )
    assert said in page
    assert said in words(box)
    assert f'href="{sheet_of(booking)}"' in box
    # Amber, because it is work to do. Red is for what is late, short or missing.
    flag = '<span class="ledger__flag ledger__flag--warning">Print the Loading Sheet again</span>'
    assert flag in timetable
    # It never stops a load: the truck is real (GODOWN-8).
    client.post(box_of(booking), {"load": yard.load(booking).mark, "everything": "yes"})
    assert yard.saved(booking).status == Status.OUT
    for address in (page_of(booking), godown):
        assert NOT_RIGHT not in client.get(address).text
        assert "Print the Loading Sheet again" not in client.get(address).text


def test_godown_5_who_changed_the_booking_reads_it_too(client, signed_in, yard, dish, booking):
    """The office cannot print it, and knows whom to call."""
    an_old_sheet(yard, dish, booking)
    signed_in(Role.OFFICE_STAFF)

    html = main_of(client, page_of(booking))

    assert "The godown prints it again, as Copy 2." in words(html)
    assert sheet_of(booking) not in html


@pytest.mark.parametrize("role", Role)
def test_role_26_each_paper_has_its_door_on_the_booking(
    client, signed_in, yard, dish, booking, role
):
    signed_in(role)

    def doors():
        html = main_of(client, page_of(booking))
        return [door for door in (sheet_of(booking), list_of(booking)) if f'href="{door}"' in html]

    may = role in GODOWN_WORK
    assert doors() == ([sheet_of(booking)] if may else [])
    yard.leaves(booking)
    assert doors() == ([list_of(booking)] if may else [])
    yard.change(booking, pieces={dish.pk: Edit(8, 9)})
    assert doors() == ([sheet_of(booking), list_of(booking)] if may else [])
    # The customer can ask for it later too.
    yard.leaves(booking)
    move_to(yard.saved(booking), Status.BACK, NOW)
    assert doors() == ([list_of(booking)] if may else [])


def test_role_18_the_pages_of_the_papers_have_no_word_about_money(client, signed_in, yard, booking):
    signed_in()
    seen = [main_of(client, sheet_of(booking))]
    yard.leaves(booking)
    seen.append(main_of(client, list_of(booking)))

    for html in seen:
        assert "Fountain" in html
        assert not re.search(r"₹|&#8377;|\b(rent|money|amount|cost|paid|balance)\b", html, re.I)
        assert not re.search(r"\b(180|2,?500)\b", words(without_made_up_names(html)))


def test_the_functions_that_home_reads_leave_out_what_has_no_load(yard, dish, booking):
    an_old_sheet(yard, dish, booking)
    estimate = yard.make({dish: 1})

    old = old_sheets(*yard.place, [yard.saved(booking), yard.saved(estimate)])

    assert set(old) == {booking.pk}
