"""The page of the Overview (docs/rules/overview.md): its words, its doors, what htmx gets, and who
opens it. What it reads is tested in test_overview.py. It is Saturday 12 December 2026, 10 in the
morning."""

import re
import uuid
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.bills.models import Kind
from apps.bills.tests.conftest import Till, cash
from apps.bills.tests.factories import PaymentFactory
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import NOW, at, on
from apps.core.tests.page_reader import words
from apps.customers.tests.factories import CustomerFactory
from apps.stock.views import STOCK_CHANGED
from apps.users.menu import SECTIONS
from apps.users.models import Role
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

OVERVIEW = "/overview/"
AN_ASK = {"HX-Request": "true"}

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def till(client):
    """An office whose Owner is signed in, and whose business details are filled in."""
    till = Till()
    BusinessDetailsFactory(business=till.business)
    client.force_login(MembershipFactory(branch=till.branch, role=Role.OWNER).user)
    return till


@pytest.fixture
def dish(till):
    return till.item(100, name="Dish", rent=Decimal("250.00"), purchase_price=Decimal("900.00"))


def part(html, title):
    """The part of the page under this heading."""
    return re.search(rf'<section[^>]* aria-labelledby="{title}">.*?</section>', html, re.S)[0]


def rows_of(client):
    """What needs the Owner: the address and the words of each row."""
    html = part(client.get(OVERVIEW).text, "needs-title")
    rows = re.findall(r'<a class="ledger__row" href="([^"]+)"[^>]*>(.*?)</a>', html, re.S)
    return [(address, words(row)) for address, row in rows]


def named(till, name):
    return CustomerFactory(business=till.business, name=name)


# ---------------------------------------------------------------------------
# Who opens it


def test_over_1_only_the_owner_has_it_and_it_is_the_last_row_of_their_menu():
    with_it = {role for role, rows in SECTIONS.items() if any(r.word == "Overview" for r in rows)}

    assert with_it == {Role.OWNER}
    assert SECTIONS[Role.OWNER][-1].page == "home:overview"


@pytest.mark.parametrize("role", [Role.ACCOUNTANT, Role.OFFICE_STAFF, Role.GODOWN_MANAGER])
def test_role_39_no_other_role_opens_it_or_sees_its_row(client, till, role):
    client.force_login(MembershipFactory(branch=till.branch, role=role).user)

    assert client.get(OVERVIEW).status_code == 403
    assert client.get(OVERVIEW, headers=AN_ASK).status_code == 403
    assert OVERVIEW not in client.get(reverse("home:home")).text


# ---------------------------------------------------------------------------
# What needs the Owner


def test_over_2_nothing_needs_the_owner_and_the_page_says_so(client, till):
    html = client.get(OVERVIEW).text

    assert "Nothing needs you today." in part(html, "needs-title")
    assert rows_of(client) == []


def test_over_2_a_late_load_says_what_to_do_and_opens_its_booking(client, till, dish):
    out = till.out({dish: 1}, at(8, 10), at(11, 10), customer=named(till, "Asha Events"))
    waits = till.trip({dish: 1}, at(9, 10), at(20, 10), now=at(5), customer=named(till, "Ravi"))

    assert rows_of(client) == [
        (
            reverse("bookings:booking", args=[waits.pk]),
            f"Ravi Booking {waits.number}, 3 days late. Mark it Out if it left. Not marked Out",
        ),
        (
            reverse("bookings:booking", args=[out.pk]),
            f"Asha Events Booking {out.number}, 1 day late. Count it, or type a new time back. "
            "Not back yet",
        ),
    ]


def test_avail_17_a_short_booking_says_how_many_and_why(client, till, dish):
    tray = till.item(90, name="Tray", purchase_price=Decimal(80))
    lacking = till.booked(
        {dish: 60},
        day=16,
        loading_at=at(15, 16),
        setup_at=at(15, 18),
        customer=named(till, "Asha Events"),
    )
    till.lose(dish, 41)
    late = till.out({tray: 90}, at(8, 10), at(10, 10), customer=named(till, "Ravi"))
    waits = till.booked(
        {tray: 20}, day=14, loading_at=at(13, 9), now=at(9), customer=named(till, "Meera")
    )

    rows = rows_of(client)

    assert rows[0][0] == reverse("bookings:booking", args=[late.pk])
    assert rows[1:] == [
        (
            reverse("bookings:booking", args=[waits.pk]),
            f"Meera Booking {waits.number}, loading tomorrow, Sun 13 Dec, 9:00 AM. "
            "20 pieces are late, from Ravi. Waits for pieces",
        ),
        (
            reverse("bookings:booking", args=[lacking.pk]),
            f"Asha Events Booking {lacking.number}, loading Tue 15 Dec, 4:00 PM. "
            "1 piece short: borrow it, or lower the booking. Short",
        ),
    ]


def test_avail_17_pieces_for_a_second_trip_have_no_loading_time(client, till, dish):
    booking = till.booked({dish: 10}, day=13, loading_at=at(12, 9), now=at(11))
    till.leaves(booking)
    till.change(booking, pieces={dish.pk: Edit(10, 60)})
    till.lose(dish, 45)

    [(_address, said)] = rows_of(client)

    assert f"Booking {booking.number}, for a second trip. 5 pieces short" in said


def test_over_2_a_bill_to_make_and_an_old_balance_open_the_final_bill(client, till, dish):
    owes = till.back({dish: 2}, day=-20, now=at(-25), customer=named(till, "Asha Events"))
    till.bill(owes)
    till.pay(owes, cash("0.50"))
    to_bill = till.back({dish: 1}, customer=named(till, "Ravi"))

    assert rows_of(client) == [
        (
            reverse("bills:final_bill", args=[to_bill.pk]),
            f"Ravi Booking {to_bill.number}, back today, Sat 12 Dec. Bill to make",
        ),
        (
            reverse("bills:final_bill", args=[owes.pk]),
            f"Asha Events Booking {owes.number}, ₹499.50 to pay, 32 days after the event. "
            "Balance due",
        ),
    ]


def test_over_2_money_to_give_back_says_how_much_and_opens_its_booking(client, till, dish):
    called_off = till.booked({dish: 4}, customer=named(till, "Asha Events"))
    till.pay(called_off, cash("5000.50"))
    till.cancel(called_off)
    too_much = till.back({dish: 4}, day=20, customer=named(till, "Ravi"))
    till.pay(too_much, cash(1300))
    till.bill(too_much)
    passed = till.make({dish: 1}, day=11, now=at(9), customer=named(till, "Beena"))
    till.pay(passed, cash(700))

    rows = rows_of(client)

    assert sorted(rows) == sorted(
        [
            (
                reverse("bookings:booking", args=[called_off.pk]),
                f"Asha Events Booking {called_off.number}, cancelled, and ₹5,000.50 still waits. "
                "Give it back, keep it or move it. To give back",
            ),
            (
                reverse("bookings:booking", args=[too_much.pk]),
                f"Ravi Booking {too_much.number}, ₹300 paid above its bill. "
                "Give it back or move it. To give back",
            ),
            (
                reverse("bookings:booking", args=[passed.pk]),
                f"Beena Estimate {passed.number}, date passed, and ₹700 still waits. "
                "Give it back or move it. To give back",
            ),
        ]
    )
    # The page it opens has the way to do it.
    for address, _said in rows:
        assert "/money-to-give-back/" in client.get(address).text


def test_book_22_a_cancelled_estimate_with_money_on_it_is_still_called_an_estimate(client, till):
    estimate = till.make({till.item(5): 1}, day=20, customer=named(till, "Beena"))
    till.pay(estimate, cash(700))
    till.cancel(estimate)

    ((_address, said),) = rows_of(client)

    assert said.startswith(f"Beena Estimate {estimate.number}, cancelled, and ₹700 still waits.")


def test_over_2_an_item_with_no_price_opens_in_its_box_over_the_page(client, till):
    item = till.item(5, name="Fountain", purchase_price=None)
    address = reverse("stock:item", args=[item.pk])

    said = "Fountain A broken piece cannot be charged. No purchase price"
    assert rows_of(client) == [(address, said)]
    assert f'hx-get="{address}" hx-target="#box"' in client.get(OVERVIEW).text


def test_paper_17_empty_business_details_open_their_page(client):
    client.force_login(MembershipFactory(owner=True).user)

    said = "Business details Every paper shows only the name of the business. Not filled in"
    assert rows_of(client) == [(reverse("users:business_details"), said)]


def test_over_2_the_rest_of_a_long_kind_waits_behind_one_tap(client, till, dish):
    for n in range(6):
        till.item(1, name=f"Item {n}", purchase_price=None)
    for _ in range(5):
        till.back({dish: 1})

    html = part(client.get(OVERVIEW).text, "needs-title")

    assert "1 more final bill to make" in html
    assert "2 more items with no purchase price" in html
    assert len(rows_of(client)) == 11


# ---------------------------------------------------------------------------
# The month


def test_over_3_and_over_7_the_three_figures_each_with_its_name(client, till, dish):
    booking = till.back({dish: 100}, day=5, now=at(1))
    till.bill(booking, discount="500")
    till.pay(booking, cash("1500.75"))
    till.booked({dish: 90})
    till.booked({dish: 90}, day=40)
    till.booked({till.item(10, name="Tray", rent=Decimal("250.50")): 1})

    html = client.get(OVERVIEW).text

    assert "Dec 2026 ₹47,750.50" in words(re.search(r'<ul class="months".*?</ul>', html, re.S)[0])
    assert words(re.search(r'<div class="stats">.*?</section>', html, re.S)[0]) == (
        "Rent booked ₹47,750.50 events of December "
        "Received ₹1,500.75 payments of December "
        "To collect ₹22,999.25 on bills made, today"
    )
    assert words(part(html, "month-title")).startswith("December 2026 November January Rent")


def test_over_3_a_month_with_more_given_back_than_received_has_a_minus(client, till, dish):
    booking = till.booked({dish: 1})
    till.cancel(booking)
    PaymentFactory(
        branch=till.branch,
        booking=booking,
        kind=Kind.GIVEN_BACK,
        amount=Decimal(1200),
        paid_on=on(12),
    )

    assert "Received −₹1,200" in words(client.get(OVERVIEW).text)


def test_over_3_the_arrows_open_another_month_and_the_page_leads_back(client, till, dish):
    till.booked({dish: 3}, day=40)

    now = client.get(OVERVIEW).text
    assert f'href="{OVERVIEW}?month=2026-11#month-title"' in now
    assert "This month" not in now

    january = client.get(OVERVIEW, {"month": "2027-01"}).text

    said = words(part(january, "month-title"))
    assert said.startswith("January 2027 This month December February Rent booked ₹750")
    assert f'href="{OVERVIEW}?month=2027-02#month-title"' in january
    assert f'href="{OVERVIEW}#month-title"' in january


def test_over_3_every_way_to_another_month_works_also_in_an_answer(client, till):
    """htmx gets a part of the template alone, and the buttons in it need their addresses too."""
    january = client.get(OVERVIEW, {"month": "2027-01"}, headers=AN_ASK).text

    ways = re.findall(r'<a class="btn" id="([a-z-]+)" href="([^"]*)" hx-get="([^"]*)"', january)
    assert ways == [
        ("month-now", f"{OVERVIEW}#month-title", OVERVIEW),
        ("month-before", f"{OVERVIEW}?month=2026-12#month-title", f"{OVERVIEW}?month=2026-12"),
        ("month-after", f"{OVERVIEW}?month=2027-02#month-title", f"{OVERVIEW}?month=2027-02"),
    ]


@pytest.mark.parametrize(
    ("pressed", "month", "goes_on"),
    [
        ("month-now", "2026-12", True),
        ("month-after", "2027-12", True),
        ("month-before", "2025-12", True),
        ("month-after", "2027-01", False),
        ("month-before", "2026-11", False),
    ],
)
def test_a_button_that_is_not_in_the_answer_hands_the_keyboard_to_the_month(
    client, till, pressed, month, goes_on
):
    ask = {**AN_ASK, "HX-Source": f"a#{pressed}"}

    answer = client.get(OVERVIEW, {"month": month}, headers=ask).text

    assert ('id="month-title" tabindex="-1" autofocus' in answer) is goes_on
    assert "autofocus" not in client.get(OVERVIEW, {"month": month}).text


def test_over_3_where_the_arrows_end_there_is_none(client, till):
    oldest = client.get(OVERVIEW, {"month": "2025-12"}).text
    newest = client.get(OVERVIEW, {"month": "2027-12"}).text

    assert 'id="month-before"' not in oldest
    assert 'id="month-after"' in oldest
    assert 'id="month-before"' in newest
    assert 'id="month-after"' not in newest


@pytest.mark.parametrize("typed", ["", "no month", "2026-13", "0000-00", "2026-12-12"])
def test_a_month_that_no_calendar_has_shows_this_month(client, till, typed):
    assert "December 2026" in part(client.get(OVERVIEW, {"month": typed}).text, "month-title")


def test_an_ask_from_inside_the_page_gets_all_but_the_frame(client, till, dish):
    till.booked({dish: 3}, day=40)

    answer = client.get(OVERVIEW, {"month": "2027-01"}, headers=AN_ASK)

    assert answer["HX-Replace-Url"] == f"{OVERVIEW}?month=2027-01"
    assert "<h1" not in answer.text
    for title in ("needs-title", "month-title", "earn-title", "months-title"):
        assert f'id="{title}"' in answer.text
    # What goes along when a save in a box asks for the page again.
    assert '<input type="hidden" name="month" value="2027-01">' in answer.text
    assert client.get(OVERVIEW, headers=AN_ASK)["HX-Replace-Url"] == OVERVIEW


def test_a_save_in_an_items_box_brings_the_page_up_to_date(client, till):
    """The box answers with an event, and the page listens to it by the same name."""
    [event] = re.findall(r'"([a-z-]+)": {', STOCK_CHANGED)

    assert f'hx-trigger="{event} from:body"' in client.get(OVERVIEW).text


# ---------------------------------------------------------------------------
# The items that earn most, and the last months


def test_over_4_an_item_with_its_events_and_its_rent_opens_in_its_box(client, till, dish):
    till.booked({dish: 3})
    till.booked({dish: 1})

    html = part(client.get(OVERVIEW).text, "earn-title")

    assert words(html) == "Items that earn most Events Rent Dish 2 events ₹1,000"
    address = reverse("stock:item", args=[dish.pk])
    assert f'href="{address}" hx-get="{address}" hx-target="#box"' in html


def test_over_4_a_month_with_nothing_in_it_says_so(client, till):
    html = client.get(OVERVIEW).text

    assert "No item is booked for December 2026." in part(html, "earn-title")
    assert "Rent booked ₹0 events of December Received ₹0" in words(html)


def test_over_5_each_month_has_its_rent_and_a_bar(client, till, dish):
    till.booked({dish: 4})
    till.back({dish: 1}, day=0, now=at(-5))

    html = part(client.get(OVERVIEW).text, "months-title")

    assert words(html) == (
        "Rent, month by month Dec 2026 ₹1,000 Nov 2026 ₹250 Oct 2026 ₹0 Sep 2026 ₹0 "
        "Aug 2026 ₹0 Jul 2026 ₹0"
    )
    assert re.findall(r'<rect width="(\d+)"', html) == ["100", "25", "0", "0", "0", "0"]


def test_over_6_a_borrowed_item_stands_on_no_row_of_the_items(client, till, dish):
    fountain = {"name": "Fountain", "lender": "Sample Group", "pieces": 1, "rent": Decimal(9)}
    till.booked({dish: 1}, borrowed={uuid.uuid7(): fountain})

    html = client.get(OVERVIEW).text

    assert "Fountain" not in html
    assert "Rent booked ₹259" in words(html)
