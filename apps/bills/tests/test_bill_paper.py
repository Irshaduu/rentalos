"""The paper of the final bill (docs/rules/papers.md, PAPER-3 to PAPER-7, PAPER-14 and PAPER-15).
What every paper shares: tests/test_papers.py. It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.bills.models import Kind, RoundTo
from apps.bills.selectors import bill_paper, find_bill
from apps.bills.tests.conftest import cash, upi
from apps.bills.tests.factories import PaymentFactory
from apps.bills.tests.test_payment_pages import words
from apps.bookings.tests.conftest import NOW, at
from apps.core.tests.paper_reader import cells, foot, pages_of, words_in
from apps.stock.services import edit_item
from apps.users.models import Role
from apps.users.selectors import letterhead_files
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

PAPER = "bills/final_bill_paper.html"
FOUNTAIN = {
    "name": "Fountain",
    "lender": "Lotus Events",
    "pieces": 2,
    "rent": Decimal(900),
    "cost": Decimal("611.11"),
}

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def details(till):
    return BusinessDetailsFactory(
        business=till.business,
        how_to_pay="UPI: sample@upi",
        bill_note="Thank you.",
        made_at=at(1),
    )


@pytest.fixture
def dish(till):
    return till.item(100, name="Dish", rent=Decimal("250.50"))


@pytest.fixture
def booking(till, details, dish):
    booking = till.back({dish: 40}, {"Dish": (37, 1)}, borrowed={uuid.uuid7(): FOUNTAIN})
    till.charge(booking, transport="1500.25")
    till.pay(booking, upi(5000), day=2)
    return booking


def paper_in(html):
    return html[html.index('<article class="paper"') : html.index("</article>")]


def printed(till, bill):
    """The pages of its file."""
    shown = bill_paper(*till.place, find_bill(*till.place, bill.pk))
    context = {"shown": shown, "details": shown.details, "file_name": shown.file_name}
    return pages_of(PAPER, context, letterhead_files(shown.details)).pages


def signed_in(client, till, role=Role.ACCOUNTANT):
    client.force_login(MembershipFactory(branch=till.branch, role=role).user)


def test_paper_14_it_says_who_what_every_line_the_payments_and_the_balance(
    client, till, details, booking, dish
):
    signed_in(client, till)
    till.bill(booking, discount=100, round_to=RoundTo.DOWN)

    page = client.get(reverse("bills:final_bill", args=[booking.pk]))
    said = words(paper_in(page.text))

    assert said == (
        f"{details.name} 12 Market Road Sample Town 600001 90000 00001 , 90000 00002 "
        f"Final bill 26-27/0001, booking {booking.number}, 12 Dec 2026 "
        f"Customer {till.customer.name} Event Wedding Date Sun 20 Dec 2026 "
        f"Venue {till.venue.name}, Sample Town "
        "Item Pieces Price of one, ₹ Amount, ₹ "
        f"{dish.category.name} Dish 40 250.50 10,020.00 "
        "Other items Fountain 2 900.00 1,800.00 "
        "Extra charges Transport 1,500.25 "
        "Missing and broken Dish, missing 3 3,200.00 9,600.00 Dish, broken 1 3,200.00 3,200.00 "
        "Rent 11,820.00 Extra charges 1,500.25 Missing and broken 12,800.00 Discount −100.00 "
        "Round-off −0.25 Final bill, ₹ 26,020.00 "
        "Paid 2 Dec 2026, UPI −5,000.00 Balance, ₹ 21,020.00 "
        "UPI: sample@upi Thank you."
    )


def test_borrow_6_the_paper_never_says_whose_it_is_or_what_it_cost_us(client, till, booking):
    signed_in(client, till)
    till.bill(booking)

    paper = paper_in(client.get(reverse("bills:final_bill", args=[booking.pk])).text)

    for secret in ("Lotus", "orrowed", "611", "1,222"):
        assert secret not in paper


def test_paper_1_and_5_the_file_prints_the_same_with_two_decimals(till, booking):
    bill, _now = till.bill(booking, discount=100, round_to=RoundTo.UP)

    (page,) = printed(till, bill)

    found = cells(page)
    for amounts in (("10,020.00",), ("Transport", "1,500.25"), ("Discount", "−100.00")):
        assert set(amounts) <= set(found)
    assert found[-6:] == [
        "Final bill, ₹",
        "26,030.00",
        "Paid 2 Dec 2026, UPI",
        "−5,000.00",
        "Balance, ₹",
        "21,030.00",
    ]
    number = f"Final bill 26-27/0001, booking {booking.number}, 12 Dec 2026"
    assert foot(page) == [number, "1 / 1"]


def test_paper_7_the_file_says_what_it_is_its_number_and_whose_it_is(client, till, booking):
    signed_in(client, till)
    bill, _now = till.bill(booking)

    answer = client.get(reverse("bills:bill_file", args=[bill.pk]) + "?download")

    name = f'filename="{till.customer.name} Final bill 26-27-0001.pdf"'
    assert answer["Content-Disposition"] == f"attachment; {name}"
    assert answer.content.startswith(b"%PDF-")


def test_paper_3_and_bill_11_a_bill_stays_as_it_was_printed(client, till, booking, dish):
    signed_in(client, till)
    bill, _now = till.bill(booking)
    address = reverse("bills:final_bill", args=[booking.pk])
    before = paper_in(client.get(address).text)

    BusinessDetailsFactory(business=till.business, name="New Name", made_at=at(13))
    edit_item(till.business, dish.pk, till.person, changes={"name": "Steel dish"})

    assert paper_in(client.get(address).text) == before
    assert find_bill(*till.place, bill.pk).number == bill.number


def test_paper_14_what_was_paid_above_the_bill_is_said_and_nobody_is_asked_to_pay(
    client, till, booking
):
    signed_in(client, till)
    till.pay(booking, cash(30000))
    till.bill(booking)
    PaymentFactory(
        branch=till.branch,
        booking=booking,
        kind=Kind.GIVEN_BACK,
        amount=Decimal(1000),
        paid_on=NOW.date(),
    )

    said = words(paper_in(client.get(reverse("bills:final_bill", args=[booking.pk])).text))

    assert "Paid 12 Dec 2026, Cash −30,000.00 Given back 12 Dec 2026, UPI 1,000.00" in said
    assert "To give back, ₹ 7,879.75" in said
    assert "sample@upi" not in said
    assert "Thank you." in said


def test_paper_15_a_cancelled_one_says_so_across_its_top_and_asks_for_no_money(till, booking):
    bill, _now = till.bill(booking)
    till.cancel_bill(bill)

    said = "".join(words_in(page._page_box) for page in printed(till, bill))
    assert said.startswith("Cancelled")
    assert "26,120.25" in said
    for word in ("Balance", "Paid", "sample@upi"):
        assert word not in said


def test_paper_4_a_long_bill_keeps_its_total_with_its_last_lines(till, details):
    items = {till.item(10, name=f"Item {n:02}"): 1 for n in range(30)}
    booking = till.back(items)
    bill, _now = till.bill(booking)

    pages = printed(till, bill)

    assert len(pages) > 1
    assert [foot(page)[1] for page in pages] == [
        f"{n} / {len(pages)}" for n in range(1, len(pages) + 1)
    ]
    # The names of the columns again, and a line of the bill above its sums.
    assert all(cells(page)[0] == "Item" for page in pages)
    assert any(cell.startswith("Item ") for cell in cells(pages[-1]))


def test_paper_4_the_last_words_never_stand_alone_on_a_page(till, details):
    """Without their rule in paper.css, 14 lines leave them alone on the second page."""
    first = till.item(10, name="Item 00")
    others = [till.item(10, name=f"Item {n:02}", category=first.category) for n in range(1, 15)]
    for lines in range(13, 16):
        bill, _now = till.bill(till.back(dict.fromkeys([first, *others][:lines], 1)))

        pages = printed(till, bill)

        assert all(cells(page) for page in pages), lines


def test_paper_8_no_other_business_and_no_other_role_gets_the_file(client, till, booking):
    bill, _now = till.bill(booking)
    signed_in(client, till, Role.OFFICE_STAFF)

    assert client.get(reverse("bills:bill_file", args=[bill.pk])).status_code == 403
