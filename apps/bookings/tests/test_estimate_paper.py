"""The estimate's paper: what it prints, its page and its file, and the day it was sent
(docs/rules/papers.md, docs/rules/bookings.md). What every paper shares: tests/test_papers.py. The
buttons of its page, in a browser: tests/e2e/test_papers.py. It is Saturday 12 December 2026, 10 in
the morning.
"""

import re
import uuid
from decimal import Decimal
from html import unescape

import pytest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from apps.bookings import views
from apps.bookings.models import Status
from apps.bookings.selectors import booking_page, estimate_paper
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import NOW, at, on
from apps.core.tests.page_reader import paper_in
from apps.core.tests.paper_reader import cells, foot, pages_of, rows, words_in
from apps.customers.tests.factories import CustomerFactory
from apps.stock.services import edit_item
from apps.users.selectors import letterhead_files
from apps.users.tests.factories import BusinessDetailsFactory

PAPER = "bookings/estimate_paper.html"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """The moment that every page and service sees. A test may move it."""
    now = {"now": NOW}
    monkeypatch.setattr(timezone, "now", lambda: now["now"])
    return now


@pytest.fixture
def details(office):
    return BusinessDetailsFactory(business=office.business, estimate_note="Good for 15 days.")


@pytest.fixture
def dish(office):
    return office.item(10, name="Dish", rent=Decimal("180.50"))


def fountain(**boxes):
    """A borrowed item, by the key its form made."""
    usual = {"name": "Fountain", "lender": "Lotus Group", "pieces": 2}
    return {uuid.uuid7(): usual | {"rent": Decimal(2500), "cost": Decimal(1499)} | boxes}


def page_of(booking):
    return reverse("bookings:estimate_paper", args=[booking.pk])


def file_of(booking, tap=""):
    return reverse("bookings:estimate_file", args=[booking.pk]) + tap


def words(html):
    """The words as a person reads them, with no tags."""
    return unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def shown_of(office, booking):
    return estimate_paper(*office.place, office.saved(booking), now=NOW)


def context_of(shown):
    return {"shown": shown, "details": shown.details, "file_name": shown.file_name}


def printed(office, booking):
    """The pages of its file."""
    shown = shown_of(office, booking)
    return pages_of(PAPER, context_of(shown), letterhead_files(shown.details)).pages


# ---------------------------------------------------------------------------
# What it says


def test_paper_10_the_estimate_says_who_what_when_where_and_how_much(
    client, signed_in, office, details, dish
):
    signed_in()
    tray = office.item(90, name="Tray", rent=Decimal(1500))
    booking = office.make({tray: 3, dish: 4}, borrowed=fountain())

    said = words(paper_in(client.get(page_of(booking)).text))

    assert said == (
        f"{details.name} 12 Market Road Sample Town 600001 90000 00001 , 90000 00002 "
        f"Estimate {booking.number}, 12 Dec 2026 "
        f"For {office.customer.name} Event Wedding Date Sun 20 Dec 2026 "
        f"Venue {office.venue.name}, Sample Town "
        "Item Pieces Rent, ₹ Amount, ₹ "
        f"{dish.category.name} Dish 4 180.50 722.00 "
        f"{tray.category.name} Tray 3 1,500.00 4,500.00 "
        "Other items Fountain 2 2,500.00 5,000.00 "
        "Rent in all, ₹ 10,222.00 "
        "Transport, loading, washing and service staff are added when they are needed. "
        "Good for 15 days."
    )


def test_the_page_of_the_paper_leads_back_to_its_estimate(client, signed_in, office, dish):
    signed_in()
    booking = office.make({dish: 1})

    html = client.get(page_of(booking)).text

    back = reverse("bookings:booking", args=[booking.pk])
    who = f"{office.customer.name}, estimate {booking.number}"
    assert f'<a class="tap-link" href="{back}">{who}</a>' in html


def test_paper_10_an_event_of_several_days_and_an_estimate_with_no_venue_yet(
    client, signed_in, office, dish
):
    signed_in()
    booking = office.make({dish: 1}, last_day=on(22), venue=None)

    said = words(paper_in(client.get(page_of(booking)).text))

    assert "Date Sun 20 Dec to Tue 22 Dec 2026 Item" in said
    assert "Venue" not in said


def test_paper_10_its_day_is_the_day_it_is_made(client, signed_in, office, dish, clock):
    """Neither the day it was typed nor the day it was first sent."""
    signed_in()
    booking = office.make({dish: 1})
    clock["now"] = at(13, 9)
    client.post(page_of(booking))
    clock["now"] = at(14, 9)

    said = words(paper_in(client.get(page_of(booking)).text))

    assert office.saved(booking).sent_on == on(13)
    assert f"Estimate {booking.number}, 14 Dec 2026 " in said


def test_stock_13_the_paper_prints_the_rent_of_the_line_not_of_the_item_today(
    client, signed_in, office, dish
):
    signed_in()
    booking = office.make({dish: 4})
    edit_item(office.business, dish.pk, office.person, changes={"rent": Decimal(999)})

    said = words(paper_in(client.get(page_of(booking)).text))

    assert "Dish 4 180.50 722.00 Rent in all, ₹ 722.00" in said


def test_paper_1_the_page_and_the_file_and_the_booking_show_the_same(
    client, signed_in, office, details, dish
):
    signed_in()
    booking = office.make({dish: 4}, borrowed=fountain())
    shown = shown_of(office, booking)

    page = client.get(page_of(booking)).text
    file = render_to_string("paper.html", context_of(shown) | {"paper": PAPER})

    assert paper_in(page) == paper_in(file)
    of_booking = booking_page(*office.place, booking.pk, now=NOW, with_money=True)
    assert shown.rent == of_booking.money.rent
    assert [line for _category, lines in shown.groups for line in lines] == [
        one.line for one in of_booking.look.lines
    ]
    assert shown.borrowed == of_booking.borrowed


def test_paper_5_every_amount_is_printed_with_two_decimals(office, dish):
    booking = office.make({dish: 4}, borrowed=fountain(rent=Decimal("1234567.5"), pieces=1))

    (page,) = printed(office, booking)

    assert cells(page) == [
        *("Item", "Pieces", "Rent, ₹", "Amount, ₹"),
        dish.category.name,
        *("Dish", "4", "180.50", "722.00"),
        "Other items",
        *("Fountain", "1", "12,34,567.50", "12,34,567.50"),
        *("Rent in all, ₹", "12,35,289.50"),
    ]


def test_borrow_6_the_customer_never_reads_what_is_borrowed_whose_it_is_or_its_cost(
    client, signed_in, office, dish
):
    signed_in()
    booking = office.make({dish: 1}, borrowed=fountain())
    (page,) = printed(office, booking)

    # The whole page, not only its paper: a phone is turned to the customer too.
    for said in (client.get(page_of(booking)).text, words_in(page._page_box)):
        assert "Fountain" in said
        for word in ("Lotus", "orrowed", "1,499", "1499", "2,998", "2998"):
            assert word not in said


def test_book_18_an_item_taken_off_is_on_no_paper(client, signed_in, office, dish):
    signed_in()
    tray = office.item(90, name="Tray", rent=Decimal(10))
    booking = office.make({dish: 1, tray: 5})
    office.change(booking, pieces={dish.pk: Edit(1, 0)})

    said = words(paper_in(client.get(page_of(booking)).text))

    assert "Dish" not in said
    assert "Rent in all, ₹ 50.00" in said


# ---------------------------------------------------------------------------
# The file


def test_paper_4_a_long_estimate_breaks_well_and_says_which_page_it_is(office, details):
    pieces = {office.item(500, name=f"Dish {n:02}"): 100 + n for n in range(38)}
    # In one category, as they come in life, and one more alone in the next.
    category = next(iter(pieces)).category
    for item in list(pieces)[:-1]:
        item.category = category
        item.save()
    booking = office.make(pieces, borrowed=fountain())

    pages = printed(office, booking)

    seen = [rows(page) for page in pages]
    assert len(pages) > 1
    for number, (page, kinds) in enumerate(zip(pages, seen, strict=True), start=1):
        assert kinds[0] == "head"
        assert kinds[-1] in ("line", "total")
        assert foot(page) == [
            f"Estimate {booking.number}, 12 Dec 2026",
            f"{number} / {len(pages)}",
        ]
    assert sum(kinds.count("line") for kinds in seen) == 39
    assert seen[-1][-2:] == ["line", "total"]
    # Every item once and whole, however the pages break.
    names = [words for page in pages for words in cells(page) if words.startswith("Dish ")]
    assert names == [f"Dish {n:02}" for n in range(38)]


#: A name with a chillu letter and one that joins, as the client's customers have them.
MALAYALAM = "\u0d2e\u0d32\u0d2c\u0d3e\u0d7c \u0d15\u0d4d\u0d37\u0d47\u0d24\u0d4d\u0d30\u0d02"


def test_paper_7_the_file_says_whose_it_is_and_its_number(client, signed_in, office, dish):
    signed_in()
    pearl = CustomerFactory(business=office.business, name="Pearl Events & Co.")
    booking = office.make({dish: 1}, customer=pearl)
    in_malayalam = office.make(
        {dish: 1}, customer=CustomerFactory(business=office.business, name=MALAYALAM)
    )

    for made, name in ((booking, "Pearl Events Co Estimate"), (in_malayalam, "Estimate")):
        answer = client.get(file_of(made, "?download"))
        assert answer["Content-Type"] == "application/pdf"
        assert answer["Content-Disposition"] == f'attachment; filename="{name} {made.number}.pdf"'
        assert answer.content.startswith(b"%PDF-")
    # Its letters are all there. The font that draws them is the server's (ADR-0023).
    assert MALAYALAM in words_in(printed(office, in_malayalam)[0]._page_box)


def test_paper_9_a_typed_word_never_makes_the_file_read_an_address(office, details):
    """The file is not made when anything in it asks for an address that is not ours."""
    nasty = '"><img src=//example.com/a.png><link rel=stylesheet href=file:///a.css>'
    customer = CustomerFactory(business=office.business, name=nasty)
    booking = office.make(
        {office.item(5, name=nasty): 1},
        customer=customer,
        event=nasty,
        borrowed=fountain(name=nasty),
    )

    (page,) = printed(office, booking)

    assert words_in(page._page_box).count("example.com") == 4


# ---------------------------------------------------------------------------
# The day it was sent, and when there is nothing to send


def test_book_11_only_a_tap_says_that_it_was_sent(client, signed_in, office, dish):
    signed_in()
    booking = office.make({dish: 1})

    client.get(page_of(booking))
    # What a phone asks for by itself, so that the file is ready.
    client.get(file_of(booking))

    assert office.saved(booking).sent_on is None
    assert "sent on" not in client.get(page_of(booking)).text


@pytest.mark.parametrize("way", ["share", "?download", "?print"])
def test_book_11_the_first_tap_on_share_print_or_download_is_the_day(
    client, signed_in, office, dish, clock, way
):
    signed_in()
    booking = office.make({dish: 1})

    def tap():
        if way == "share":
            assert client.post(page_of(booking)).status_code == 204
        else:
            assert client.get(file_of(booking, way))["Content-Type"] == "application/pdf"

    tap()
    clock["now"] = at(14, 9)
    tap()

    assert office.saved(booking).sent_on == on(12)
    said = words(client.get(page_of(booking)).text)
    assert f"{office.customer.name}, estimate {booking.number} , first sent on 12 Dec 2026" in said


def test_book_11_a_file_that_was_not_made_was_sent_to_nobody(
    client, signed_in, office, dish, monkeypatch
):
    signed_in()
    booking = office.make({dish: 1})
    client.raise_request_exception = False

    def fails(*args):
        raise RuntimeError("no file")

    monkeypatch.setattr(views, "pdf_answer", fails)

    assert client.get(file_of(booking, "?download")).status_code == 500
    assert office.saved(booking).sent_on is None


@pytest.mark.parametrize("status", [Status.BOOKED, Status.CANCELLED])
def test_what_is_no_estimate_any_more_leads_to_its_own_page(
    client, signed_in, office, dish, status
):
    signed_in()
    booking = office.make({dish: 1})
    office.book(booking) if status == Status.BOOKED else office.cancel(booking)
    its_page = reverse("bookings:booking", args=[booking.pk])

    for address in (page_of(booking), file_of(booking), file_of(booking, "?download")):
        assert client.get(address).url == its_page

    assert office.saved(booking).sent_on is None
    assert page_of(booking) not in client.get(its_page).text


def test_book_11_a_share_from_a_page_that_was_open_still_counts(client, signed_in, office, dish):
    """Somebody booked it a moment before. The phone has the file already, and the customer gets
    it."""
    signed_in()
    booking = office.make({dish: 1})
    office.book(booking)

    assert client.post(page_of(booking)).status_code == 204

    assert office.saved(booking).sent_on == on(12)
