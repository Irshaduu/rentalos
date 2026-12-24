"""The Missing & Damage bill: what it prints, its page and its file, and what it waits for
(docs/rules/papers.md, PAPER-13; docs/rules/godown.md, GODOWN-20 and GODOWN-22). What every paper
shares: tests/test_papers.py. It is Saturday 12 December 2026, 10 in the morning, and the load of
these tests left on Friday.
"""

import re
import uuid
from decimal import Decimal
from html import unescape

import pytest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Status
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import move_to
from apps.core.tests.paper_reader import cells, foot, pages_of, rows, words_in
from apps.customers.tests.factories import CustomerFactory
from apps.godown.selectors import damage_bill, gone_of
from apps.godown.services import set_borrowed_price
from apps.stock.services import edit_item
from apps.users.models import Role
from apps.users.selectors import letterhead_files
from apps.users.tests.factories import BusinessDetailsFactory

PAPER = "godown/damage_bill.html"
FOUNTAIN = {
    "name": "Fountain",
    "lender": "Lotus Group",
    "pieces": 3,
    "rent": Decimal("2500.00"),
    "cost": Decimal("1499.00"),
}
LEFT, DUE_BACK = at(11, 14), at(14, 11)
NO_PRICE = "The bill can be sent once the Owner or the Accountant has typed what one costs."
FIND_IT = (
    "If you find a missing piece, bring it back or call us before the final bill, and it is taken "
    "off."
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """The moment that every page and service sees. A test may move it."""
    now = {"now": NOW}
    monkeypatch.setattr(timezone, "now", lambda: now["now"])
    return now


@pytest.fixture
def details(yard):
    return BusinessDetailsFactory(business=yard.business)


@pytest.fixture
def dish(yard):
    return yard.item(20, name="Dish", purchase_price=Decimal("3200.50"))


@pytest.fixture
def lamp(yard):
    return yard.item(4, name="Lamp", purchase_price=None)


@pytest.fixture
def out(yard, dish, lamp):
    """8 dishes, 1 lamp and 3 borrowed fountains are out."""
    borrowed = {uuid.uuid7(): FOUNTAIN}
    booking = yard.trip({dish: 8, lamp: 1}, LEFT, DUE_BACK, now=at(11, 9), borrowed=borrowed)
    yard.leaves(booking, now=LEFT)
    return booking


def set_price(yard, item, price):
    edit_item(yard.business, item.pk, yard.person, changes={"purchase_price": price})


def fountain_costs(yard, booking, price):
    key = yard.borrowed(booking, "Fountain").pk
    set_borrowed_price(*yard.place, key, yard.person, price=price)


def page_of(booking):
    return reverse("godown:damage_bill", args=[booking.pk])


def file_of(booking, tap=""):
    return reverse("godown:damage_file", args=[booking.pk]) + tap


def paper_in(html):
    return html[html.index('<article class="paper"') : html.index("</article>")]


def words(html):
    """The words as a person reads them, with no tags."""
    return unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def bill_of(yard, booking):
    return damage_bill(*yard.place, yard.saved(booking), now=NOW)


def context_of(shown):
    return {"shown": shown, "details": shown.details, "file_name": shown.file_name}


def printed(yard, booking):
    """The pages of its file."""
    shown = bill_of(yard, booking)
    return pages_of(PAPER, context_of(shown), letterhead_files(shown.details)).pages


def gone_card(client, booking):
    """The card Missing and broken of the booking's page."""
    html = client.get(reverse("bookings:booking", args=[booking.pk])).text
    card = re.search(
        r'<section class="card" aria-labelledby="gone-title">.*?</section>', html, re.S
    )
    return card[0] if card else ""


# ---------------------------------------------------------------------------
# What it says


def test_paper_13_the_bill_says_what_is_gone_with_its_price_and_the_total(
    client, signed_in, yard, details, out
):
    signed_in(Role.OFFICE_STAFF)
    yard.counted(out, {"Dish": (6, 1), "Fountain": (2, 0)})
    fountain_costs(yard, out, Decimal(9000))

    said = words(paper_in(client.get(page_of(out)).text))

    assert said == (
        f"{details.name} 12 Market Road Sample Town 600001 90000 00001 , 90000 00002 "
        f"Missing & Damage Booking {out.number}, 12 Dec 2026 "
        f"Customer {yard.customer.name} Event Wedding Date Mon 14 Dec 2026 "
        f"Venue {yard.venue.name}, Sample Town "
        "Item What happened Pieces Price, ₹ Amount, ₹ "
        "Dish Did not come back 2 3,200.50 6,401.00 "
        "Dish Came back broken 1 3,200.50 3,200.50 "
        "Fountain Did not come back 1 9,000.00 9,000.00 "
        f"Total, ₹ 18,601.50 {FIND_IT}"
    )


def test_paper_13_with_only_broken_pieces_it_asks_nobody_to_look_for_one(yard, out):
    yard.counted(out, {"Dish": (8, 2)})

    (page,) = printed(yard, out)

    assert "bring it back" not in words_in(page._page_box)
    assert cells(page)[5:] == [
        *("Dish", "Came back broken", "2", "3,200.50", "6,401.00"),
        *("Total, ₹", "6,401.00"),
    ]


def test_paper_13_an_event_of_several_days(client, signed_in, yard, dish):
    signed_in(Role.OFFICE_STAFF)
    booking = yard.make({dish: 2}, 14, last_day=on(16), booked=True)
    yard.leaves(booking)
    yard.counted(booking, {"Dish": (1, 0)})

    said = words(paper_in(client.get(page_of(booking)).text))

    assert "Event Wedding Date Mon 14 Dec to Wed 16 Dec 2026 Venue" in said


def test_paper_13_its_day_is_the_day_it_is_made(client, signed_in, yard, out, clock):
    signed_in(Role.OFFICE_STAFF)
    yard.counted(out, {"Dish": (6, 0)})
    clock["now"] = at(15, 9)

    said = words(paper_in(client.get(page_of(out)).text))

    assert f"Missing & Damage Booking {out.number}, 15 Dec 2026 " in said


def test_paper_1_the_page_and_the_file_show_the_same(client, signed_in, yard, details, out):
    signed_in(Role.OFFICE_STAFF)
    yard.counted(out, {"Dish": (6, 1)})
    shown = bill_of(yard, out)

    page = client.get(page_of(out)).text
    file = render_to_string("paper.html", context_of(shown) | {"paper": PAPER})

    assert paper_in(page) == paper_in(file)
    # And both read what the booking's page and the final bill read.
    assert shown.gone == gone_of(*yard.place, out, with_prices=True)


def test_paper_5_every_amount_is_printed_with_two_decimals(yard, dish):
    big = yard.item(2500, name="Tray", purchase_price=Decimal("1234.50"))
    booking = yard.trip({dish: 1, big: 2000}, LEFT, DUE_BACK, now=at(11, 9))
    yard.leaves(booking, now=LEFT)
    yard.counted(booking, {"Dish": (0, 0), "Tray": (800, 0)})

    (page,) = printed(yard, booking)

    assert cells(page) == [
        *("Item", "What happened", "Pieces", "Price, ₹", "Amount, ₹"),
        *("Dish", "Did not come back", "1", "3,200.50", "3,200.50"),
        *("Tray", "Did not come back", "1,200", "1,234.50", "14,81,400.00"),
        *("Total, ₹", "14,84,600.50"),
    ]


def test_borrow_6_the_customer_never_reads_what_is_borrowed_whose_it_is_or_its_cost(
    client, signed_in, yard, out
):
    signed_in(Role.OFFICE_STAFF)
    yard.counted(out, {"Fountain": (2, 1)})
    fountain_costs(yard, out, Decimal(9000))
    (page,) = printed(yard, out)

    # The whole page, not only its paper: a phone is turned to the customer too.
    for said in (client.get(page_of(out)).text, words_in(page._page_box)):
        assert said.count("Fountain") == 2
        for word in ("Lotus", "orrowed", "1,499", "2,500"):
            assert word not in said


def test_godown_16_the_bill_keeps_the_price_of_the_day_of_the_count(yard, dish, out):
    yard.counted(out, {"Dish": (6, 0)})
    set_price(yard, dish, Decimal(4000))

    assert bill_of(yard, out).gone.amount == Decimal("6401.00")


def test_godown_19_and_24_a_piece_that_came_back_is_off_the_bill_until_that_is_undone(yard, out):
    yard.counted(out, {"Dish": (5, 0)})

    def on_the_bill():
        shown = bill_of(yard, out)
        return [(one.name, one.kind, one.pieces) for one in shown.gone.rows] if shown else None

    yard.came_back(out, "Dish", whole=1, broken=1)
    assert on_the_bill() == [("Dish", "missing", 1), ("Dish", "broken", 1)]
    yard.came_back(out, "Dish", whole=1)
    assert on_the_bill() == [("Dish", "broken", 1)]
    for back in yard.times_back(out):
        yard.undo_came_back(back.first)
    assert on_the_bill() == [("Dish", "missing", 3)]


# ---------------------------------------------------------------------------
# The file


def test_paper_4_a_long_bill_breaks_well_and_says_which_page_it_is(yard, details):
    pieces = {
        yard.item(5, name=f"Dish {n:02}", purchase_price=Decimal(100 + n)): 1 for n in range(45)
    }
    booking = yard.trip(pieces, LEFT, DUE_BACK, now=at(11, 9))
    yard.leaves(booking, now=LEFT)
    yard.counted(booking, {item.name: (0, 0) for item in pieces})

    pages = printed(yard, booking)

    seen = [rows(page) for page in pages]
    assert len(pages) > 1
    for number, (page, kinds) in enumerate(zip(pages, seen, strict=True), start=1):
        assert kinds[0] == "head"
        assert foot(page) == [
            f"Missing & Damage Booking {booking.number}, 12 Dec 2026",
            f"{number} / {len(pages)}",
        ]
    assert seen[-1][-2:] == ["line", "total"]
    # Every item once and whole, however the pages break.
    names = [words for page in pages for words in cells(page) if words.startswith("Dish ")]
    assert sorted(names) == [f"Dish {n:02}" for n in range(45)]


def test_paper_7_the_file_says_whose_it_is_and_its_number(client, signed_in, yard, dish):
    signed_in(Role.ACCOUNTANT)
    pearl = CustomerFactory(business=yard.business, name="Pearl Events & Co.")
    booking = yard.trip({dish: 2}, LEFT, DUE_BACK, now=at(11, 9), customer=pearl)
    yard.leaves(booking, now=LEFT)
    yard.counted(booking, {"Dish": (1, 0)})

    answer = client.get(file_of(booking, "?download"))

    assert answer["Content-Type"] == "application/pdf"
    name = f"Pearl Events Co Missing and Damage {booking.number}.pdf"
    assert answer["Content-Disposition"] == f'attachment; filename="{name}"'
    assert answer.content.startswith(b"%PDF-")


# ---------------------------------------------------------------------------
# What it waits for


def test_godown_22_the_bill_waits_for_every_price_and_names_the_item(yard, lamp, out):
    yard.counted(out, {"Dish": (6, 0), "Lamp": (0, 0), "Fountain": (1, 1)})

    # Each item once, also when some of it is missing and some is broken.
    assert bill_of(yard, out).why_not == f"No price yet: Lamp, Fountain. {NO_PRICE}"
    set_price(yard, lamp, Decimal(800))
    assert bill_of(yard, out).why_not == f"No price yet: Fountain. {NO_PRICE}"
    fountain_costs(yard, out, Decimal(9000))
    assert bill_of(yard, out).why_not == ""


def test_godown_22_no_page_and_no_file_leaves_before_every_price_is_there(
    client, signed_in, yard, lamp, out
):
    signed_in(Role.OFFICE_STAFF)
    yard.counted(out, {"Dish": (6, 0), "Lamp": (0, 0)})
    its_page = reverse("bookings:booking", args=[out.pk])
    waits = f"No price yet: Lamp. {NO_PRICE}"

    for address in (page_of(out), file_of(out), file_of(out, "?download")):
        answer = client.get(address, follow=True)
        assert [to for to, _status in answer.redirect_chain] == [its_page]
        assert [str(said) for said in answer.context["messages"]] == [waits]

    card = gone_card(client, out)
    assert waits in words(card)
    assert page_of(out) not in card
    set_price(yard, lamp, Decimal(800))
    card = gone_card(client, out)
    assert "No price yet" not in card
    assert page_of(out) in card
    assert client.get(page_of(out)).status_code == 200


# ---------------------------------------------------------------------------
# Who sends it, and when there is one


@pytest.mark.parametrize(
    ("role", "sends"),
    [
        (Role.OWNER, True),
        (Role.ACCOUNTANT, True),
        (Role.OFFICE_STAFF, True),
        (Role.GODOWN_MANAGER, False),
    ],
)
def test_role_31_who_may_send_the_bill_finds_it_on_the_booking(
    client, signed_in, yard, lamp, out, role, sends
):
    signed_in(role)
    yard.counted(out, {"Dish": (6, 0), "Lamp": (0, 0)})

    # The godown is not told what a bill waits for: that is a word about money (ROLE-18).
    assert (NO_PRICE in words(gone_card(client, out))) == sends
    set_price(yard, lamp, Decimal(800))
    assert (page_of(out) in gone_card(client, out)) == sends
    for address in (page_of(out), file_of(out)):
        assert client.get(address).status_code == (200 if sends else 403)


@pytest.mark.parametrize("state", ["out", "all came back", "found again", "billed"])
def test_godown_20_with_nothing_open_there_is_no_bill_to_send(client, signed_in, yard, out, state):
    """Its address, kept from before, leads to the booking's page."""
    signed_in(Role.OFFICE_STAFF)
    if state != "out":
        yard.counted(out, {} if state == "all came back" else {"Dish": (6, 0)})
    if state == "found again":
        yard.came_back(out, "Dish", whole=2)
    if state == "billed":
        # The final bill charges the same pieces, so this one would ask for them twice.
        move_to(yard.saved(out), Status.BILLED, NOW)

    assert bill_of(yard, out) is None
    its_page = reverse("bookings:booking", args=[out.pk])
    for address in (page_of(out), file_of(out), file_of(out, "?download")):
        assert client.get(address).url == its_page
    assert page_of(out) not in client.get(its_page).text
