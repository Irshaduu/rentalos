"""Accounts, all payments and the file of a month (docs/rules/bills.md, BILL-24 and BILL-25), and
the pages of money to give back (BILL-21 to BILL-23, BILL-26).

The rules of that money are tested at its services (test_money_to_give_back.py). It is Saturday
12 December 2026, 10 in the morning.
"""

import csv
import re
import uuid
from datetime import timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.bills import selectors
from apps.bills.accounts import accounts_page, month_as_csv, payments_of_month
from apps.bills.models import Kind, Way
from apps.bills.selectors import money_so_far, money_to_give_back
from apps.bills.tests.conftest import Desk, cash, upi
from apps.bookings.tests.conftest import NOW, at, on
from apps.businesses.tests.factories import BranchFactory
from apps.core.tests.page_reader import boxes_of, notices, without_random_digits, words
from apps.customers.tests.factories import CustomerFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

IN_A_BOX = {"HX-Request": "true"}
ACCOUNTS = "/accounts/"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def signed_in(client, till):
    """Signs this browser in as a person of this branch with this role."""

    def sign_in(role=Role.ACCOUNTANT):
        member = MembershipFactory(branch=till.branch, role=role)
        client.force_login(member.user)
        return member.user

    return sign_in


@pytest.fixture
def dish(till):
    return till.item(1000, name="Chafing dish", rent=250)


@pytest.fixture
def cancelled(till, dish):
    """A cancelled booking with 5,000 on it."""
    booking = till.booked({dish: 40})
    till.pay(booking, cash(5000), day=5, now=at(5, 11))
    till.cancel(booking)
    return till.saved(booking)


def billed(till, dish, day, *paid):
    """A final bill of 1,000 for an event on this day, with what was paid on it."""
    booking = till.back({dish: 4}, day=day)
    till.bill(booking)
    for amount in paid:
        till.pay(booking, upi(amount))
    return till.saved(booking)


def card(html, title):
    """The words of the card with this title."""
    start = html.index(f'aria-labelledby="{title}"')
    return words(html[html.rindex("<section", 0, start) : html.index("</section>", start)])


def page_of(booking):
    return reverse("bookings:booking", args=[booking.pk])


# ---------------------------------------------------------------------------
# Accounts


def test_bill_24_accounts_lists_the_work_that_waits_the_oldest_event_first(till, dish, cancelled):
    newer, older = billed(till, dish, 18, 300), billed(till, dish, 15)
    billed(till, dish, 14, 1000)
    counted_later, counted = till.back({dish: 2}, day=17), till.back({dish: 1}, day=13)

    shown = accounts_page(*till.place, now=NOW)

    assert [(one.booking, one.amount) for one in shown.to_give_back] == [(cancelled, 5000)]
    assert [(one.booking, one.rent) for one in shown.to_make] == [
        (counted, 250),
        (counted_later, 500),
    ]
    assert all(one.back_on for one in shown.to_make)
    assert [(one.booking, one.billed, one.paid, one.balance) for one in shown.due] == [
        (older, 1000, 0, 1000),
        (newer, 1000, 300, 700),
    ]
    assert shown.to_collect == 1700


def test_bill_24_a_balance_is_the_one_of_the_booking_itself(till, dish):
    """Accounts adds up in the database, and a booking's page row by row."""
    paid = {13: [1], 14: [], 15: [999]}
    bookings = [billed(till, dish, day, *amounts) for day, amounts in paid.items()]

    shown = accounts_page(*till.place, now=NOW)

    assert [(one.billed, one.paid) for one in shown.due] == [
        (so_far.sums.total, so_far.paid)
        for so_far in (money_so_far(*till.place, one) for one in bookings)
    ]


def test_bill_13_and_24_a_booking_whose_bill_was_cancelled_is_to_make_again(till, dish):
    booking = billed(till, dish, 15)
    till.cancel_bill(till.the_bill(booking))

    shown = accounts_page(*till.place, now=NOW)

    assert [one.booking for one in shown.to_make] == [booking]
    assert shown.due == []


def listed(payments):
    return [(day.date, [one.amount for one in day.rows]) for day in payments.days]


def sums(way_sums):
    return [(one.way, one.amount) for one in way_sums]


def test_bill_24_the_last_7_days_go_by_the_day_typed_so_a_late_one_is_not_missed(till, dish):
    booking = till.booked({dish: 40}, now=at(1, 9))
    till.pay(booking, cash(1), day=5, now=at(5, 23, 59))
    till.pay(booking, cash(2), day=6, now=at(6, 0))
    # Paid long ago, and typed only today.
    till.pay(booking, upi(3), day=-20, now=at(12, 9))
    till.pay(booking, cash(4), day=12, now=at(12, 8))

    shown = accounts_page(*till.place, now=NOW).payments

    assert listed(shown) == [(on(12), [3, 4]), (on(6), [2])]
    assert sums(shown.received) == [("Cash", 6), ("UPI", 3)]


def test_bill_23_and_25_only_money_that_changed_hands_is_on_the_lists(till, dish, cancelled):
    """Kept and moved money stands on its bookings, and is in no sum of money received."""
    other = till.booked({dish: 1})
    till.money_back(cancelled, upi(700))
    till.keep(cancelled, 800)
    till.move(cancelled, other, 900)
    (wrong,), _now = till.pay(other, cash(60))
    till.correct(wrong, cash(50))

    for shown, received in (
        # The 5,000 was typed a week ago, so Accounts does not show it any more.
        (accounts_page(*till.place, now=NOW).payments, 50),
        (payments_of_month(*till.place, on(1)), 5050),
    ):
        assert sums(shown.given_back) == [("UPI", 700)]
        assert sums(shown.received) == [("Cash", received)]
        assert {one.kind for day in shown.days for one in day.rows} <= {
            Kind.RECEIVED,
            Kind.GIVEN_BACK,
        }


def test_role_49_and_bill_24_the_page_says_it_in_words(client, signed_in, till, dish, cancelled):
    signed_in()
    billed(till, dish, 15, "200.50")
    till.back({dish: 1}, day=13)
    too_much = till.back({dish: 4}, day=14)
    till.pay(too_much, cash(1100))
    till.bill(too_much)

    html = client.get(ACCOUNTS).text

    who = till.customer.name
    assert "₹799.50 to collect, from 1 booking." in words(html)
    assert (
        f"14 Dec {who} Wedding . Paid too much Paid too much ₹100 "
        f"20 Dec {who} Wedding . Cancelled Cancelled ₹5,000"
    ) in card(html, "give-back-title")
    assert f"13 Dec {who} Wedding . Back" in card(html, "make-title")
    assert f"15 Dec {who} Wedding Bill ₹1,000 Paid ₹200.50 Balance ₹799.50" in card(
        html, "due-title"
    )
    paid = card(html, "paid-title")
    assert paid.startswith("Payments, last 7 days Cash ₹1,100, UPI ₹200.50")
    # In the order to do it.
    titles = re.findall(r'<h2 class="ledger__title" id="([\w-]+)"', html)
    assert titles == ["give-back-title", "make-title", "due-title", "paid-title"]


def test_bill_24_a_day_of_another_year_says_its_year(client, signed_in, till, dish, monkeypatch):
    """The oldest ones stand first, and would read like days of this year."""
    signed_in()
    due = billed(till, dish, 15)
    till.back({dish: 1}, day=13)
    till.pay(due, cash(100), day=10)
    who = till.customer.name
    html = client.get(ACCOUNTS).text
    assert f"15 Dec {who}" in card(html, "due-title")
    assert "Dated 10 Dec" in card(html, "paid-title")
    assert "2026" not in without_random_digits(card(html, "paid-title"))

    later = NOW + timedelta(days=60)
    till.pay(due, cash(100), day=11, now=later)
    monkeypatch.setattr(timezone, "now", lambda: later)
    signed_in()
    html = client.get(ACCOUNTS).text

    assert f"15 Dec 2026 {who} Wedding" in card(html, "due-title")
    to_make = card(html, "make-title")
    assert f"13 Dec 2026 {who} Wedding" in to_make
    # Once under the name, for a phone, and once in its column, for a wide screen.
    assert len(re.findall(r"\b\w{3} \d+ Dec 2026", to_make)) == 2
    assert re.search(r"Back \w{3} \d+ Dec 2026", to_make)
    assert "Dated 11 Dec 2026" in card(html, "paid-title")


def test_bill_24_with_no_work_the_page_says_so(client, signed_in):
    signed_in()

    html = client.get(ACCOUNTS).text

    said = words(html)
    for one in (
        "Nothing to collect.",
        "No bills to make.",
        "Nothing is due.",
        "No payment in the last 7 days.",
    ):
        assert one in said
    assert "give-back-title" not in html


def test_bill_22_a_payment_corrected_while_accounts_opens_only_leaves_its_list(
    client, signed_in, till, cancelled, monkeypatch
):
    """The page reads which bookings have money, and then how much. Somebody can correct the only
    payment of one between the two."""
    signed_in()
    (payment,) = till.payments(cancelled)
    read = selectors.paid_on_each

    def corrected_first(business, branch, bookings):
        if cancelled in bookings and till.paid(cancelled):
            till.correct(payment, why="typed_twice")
        return read(business, branch, bookings)

    monkeypatch.setattr(selectors, "paid_on_each", corrected_first)
    html = client.get(ACCOUNTS).text

    assert till.paid(cancelled) == 0
    assert "give-back-title" not in html


def test_accounts_of_another_branch_are_its_own(till, dish, cancelled):
    elsewhere = Desk(branch=BranchFactory(business=till.business))

    shown = accounts_page(*elsewhere.place, now=NOW)

    assert (shown.to_give_back, shown.to_make, shown.due, shown.payments.days) == ([], [], [], [])


# ---------------------------------------------------------------------------
# All payments, and the file


def test_bill_25_a_month_shows_each_day_once_by_the_day_it_was_paid(till, dish):
    booking = till.booked({dish: 400}, now=at(-20, 9))
    # The first and the last day of the month, and the days beside them.
    for day, amount in ((0, 1), (1, 2), (3, 4), (12, 8)):
        till.pay(booking, cash(amount), day=day)
    till.pay(booking, upi(16), day=3)

    december, november = (payments_of_month(*till.place, on(day)) for day in (1, -29))

    assert listed(december) == [(on(12), [8]), (on(3), [16, 4]), (on(1), [2])]
    assert sums(december.received) == [("Cash", 14), ("UPI", 16)]
    assert listed(november) == [(on(0), [1])]


def test_bill_25_the_page_goes_from_the_first_payment_to_this_month(client, signed_in, till, dish):
    signed_in()
    till.pay(till.booked({dish: 40}, now=at(-60, 9)), cash(70), day=-40, now=at(-39, 9))

    now = client.get("/accounts/payments/").text
    first = client.get("/accounts/payments/?month=2026-10").text

    assert "₹0 received in December 2026." in words(now)
    assert 'href="/accounts/payments/?month=2026-11"' in now
    # There is no later month, and nothing to save.
    assert "payments/file/" not in now
    assert "₹70 received in October 2026." in words(first)
    assert 'href="/accounts/payments/file/?month=2026-10&amp;download"' in first
    # A month that has no page shows the nearest one.
    for asked, month in (("2020-01", "October"), ("2030-01", "December"), ("what", "December")):
        assert f"received in {month} 2026." in words(
            client.get(f"/accounts/payments/?month={asked}").text
        )


def test_bill_25_the_month_says_what_came_in_less_what_went_back(
    client, signed_in, till, cancelled
):
    signed_in()
    till.money_back(cancelled, upi("1200.50"))

    html = client.get("/accounts/payments/").text

    assert "₹3,799.50 received in December 2026, less what was given back." in words(html)
    assert "December 2026 Cash ₹5,000 Given back: UPI ₹1,200.50" in card(html, "paid-title")
    assert "−₹1,200.50" in card(html, "paid-title")


def cells(written, split_at=","):
    return list(csv.reader(StringIO(written.decode("utf-8-sig")), delimiter=split_at))


def test_bill_25_the_file_has_the_month_with_what_came_and_what_went_back(
    client, signed_in, till, dish
):
    signed_in()
    malayalam = CustomerFactory(business=till.business, name="ഓണം ഇവന്റ്സ്")
    booking = till.booked({dish: 40}, customer=malayalam)
    till.pay(booking, cash("1250.50", "Slip, 4"), upi(3000), day=11)
    till.cancel(booking)
    till.money_back(booking, upi(200), day=12)
    till.keep(booking, 100)

    response = client.get("/accounts/payments/file/?month=2026-12&download")

    assert response["Content-Type"] == "text/csv; charset=utf-8"
    assert response["Content-Disposition"] == 'attachment; filename="payments-2026-12.csv"'
    # Excel reads it as UTF-8 only with this mark.
    assert response.content.startswith(b"\xef\xbb\xbf")
    same = [str(booking.number), "ഓണം ഇവന്റ്സ്", "Wedding"]
    assert cells(response.content) == [
        ["Date", "Booking", "Customer", "Event", "How", "Reference", "Received", "Given back"],
        ["2026-12-11", *same, "Cash", "Slip, 4", "1250.50", ""],
        ["2026-12-11", *same, "UPI", "", "3000.00", ""],
        ["2026-12-12", *same, "UPI", "", "", "200.00"],
    ]


@pytest.mark.parametrize("sign", ["=", "+", "-", "@", " =", "＝", "＋"])
def test_bill_25_no_cell_of_the_file_starts_a_formula(till, dish, sign):
    name = f'{sign}HYPERLINK("http://example.com";"Pearl")'
    who = CustomerFactory(business=till.business, name=name)
    booking = till.booked({dish: 40}, customer=who, event=f"{sign}1+1")
    till.pay(booking, cash(5, f"{sign}2"))

    written = month_as_csv(*till.place, on(1))

    _head, row = cells(written)
    assert [row[2], row[3], row[5]] == [f"'{name}", f"'{sign.strip()}1+1", f"'{sign.strip()}2"]


@pytest.mark.parametrize("split_at", [";", "\t"])
@pytest.mark.parametrize("sign", ["=", "+", "-", "@", " =", "＝", "＋"])
def test_bill_25_no_cell_starts_a_formula_where_a_spreadsheet_splits_at_another_sign(
    till, dish, sign, split_at
):
    """Excel does so where the comma stands in a decimal. The quotes do not hold it back there."""
    name = f"x{split_at}{sign}1+1{split_at}{sign}2{split_at}y"
    who = CustomerFactory(business=till.business, name=name)
    till.pay(till.booked({dish: 40}, customer=who), cash(5))

    written = month_as_csv(*till.place, on(1))

    _head, row = cells(written)
    assert row[2] == f"x{split_at}'{sign}1+1{split_at}'{sign}2{split_at}y"
    _head, split = cells(written, split_at)
    assert split[1:3] == [f"'{sign}1+1", f"'{sign}2"]


@pytest.mark.parametrize("before", ['"', '""', '"""', '" ', ' "', "＂"])
@pytest.mark.parametrize("sign", ["=", "＝"])
def test_bill_25_a_quotation_mark_hides_no_formula_where_a_spreadsheet_splits_at_another_sign(
    till, dish, sign, before
):
    """The file writes the mark twice. A spreadsheet that splits there reads the two as an empty
    pair, and then the sign."""
    name = f"x;{before}{sign}1+1\t{before}{sign}2"
    who = CustomerFactory(business=till.business, name=name)
    till.pay(till.booked({dish: 40}, customer=who), cash(5))

    written = month_as_csv(*till.place, on(1))

    _head, row = cells(written)
    assert row[2] == f"x;'{before}{sign}1+1\t'{before}{sign}2"
    for split_at in (";", "\t"):
        _head, split = cells(written, split_at)
        assert split[1].startswith("'")


def test_bill_25_a_tab_between_digits_hides_no_formula(till, dish):
    """Digits with only signs between them are held as one, and a tab would cut them in two."""
    who = CustomerFactory(business=till.business, name="1\t-2")
    till.pay(till.booked({dish: 40}, customer=who), cash(5))

    _head, split = cells(month_as_csv(*till.place, on(1)), "\t")

    assert split[1].startswith("'-2")


@pytest.mark.parametrize(
    "reference",
    [
        "000123",
        "402512345678",
        "4025123456789012",
        "4025 1234",
        "12/5",
        "10-12-2026",
        "12E45",
        "1.50",
    ],
)
def test_bill_25_a_reference_of_digits_stays_as_it_was_typed(till, dish, reference):
    """A spreadsheet reads it as a number or a date: 000123 is then 123, and the last digits of a
    long one are gone."""
    till.pay(till.booked({dish: 40}), cash(5, reference))

    _head, row = cells(month_as_csv(*till.place, on(1)))

    assert row[5] == f"'{reference}"
    # The day, the booking's number and the amount are read as what they are.
    assert not any(row[one].startswith("'") for one in (0, 1, 6))


@pytest.mark.parametrize(
    "reference", ["UTR 402512345678", "Slip, 4", "HDFC0001234", "4 Dec, by Anu"]
)
def test_bill_25_a_reference_with_words_stays_as_it_is(till, dish, reference):
    till.pay(till.booked({dish: 40}), cash(5, reference))

    _head, row = cells(month_as_csv(*till.place, on(1)))

    assert row[5] == reference


# ---------------------------------------------------------------------------
# The box for money that waits


def box_address(booking, key=None, way_back=""):
    address = reverse("bills:money_to_give_back", args=[booking.pk, key or uuid.uuid7()])
    return f"{address}{way_back}"


#: What the box sends when nothing in it was touched yet.
OPENED = {
    "opened_on": "2026-12-12",
    "amount": "5000",
    "way": "upi",
    "reference": "",
    "paid_on": "2026-12-12",
    "to": "",
}


def test_the_box_opens_with_all_that_waits_and_no_choice_made_for_anybody(
    client, signed_in, till, cancelled
):
    signed_in()

    html = client.get(box_address(cancelled), headers=IN_A_BOX).text

    boxes = boxes_of(html, "waiting-money")
    boxes.pop("csrfmiddlewaretoken")
    boxes.setdefault("to", "")
    assert boxes == OPENED
    said = words(html)
    assert "Left on a cancelled booking ₹5,000" in said
    assert "Give it back Keep it Move it" in said
    assert "This customer has no other booking that takes money." in said


def test_bill_21_money_above_a_bill_can_not_be_kept_on_the_page(client, signed_in, till, dish):
    signed_in()
    booking = till.back({dish: 4})
    till.pay(booking, cash(1500))
    till.bill(booking)

    html = client.get(box_address(booking), headers=IN_A_BOX).text
    refused = client.post(box_address(booking), OPENED | {"amount": "500", "choice": "keep"})

    assert "Paid above the final bill ₹500" in words(html)
    assert "Keep it" not in words(html)
    assert refused.status_code == 422
    assert "Pick what happens to it." in words(refused.text)
    assert till.waits(booking) == 500


@pytest.mark.parametrize(
    ("typed", "said", "row"),
    [
        (
            {"choice": "give_back", "amount": "2000", "way": "cash", "reference": "A1"},
            "₹2,000 is given back, Cash. ₹3,000 still waits.",
            (Kind.GIVEN_BACK, Way.CASH, 2000, "A1"),
        ),
        (
            # What the other choices ask for is hidden, so nothing in it counts.
            {"choice": "keep", "way": "gold", "paid_on": "", "reference": "x" * 200},
            "₹5,000 is kept, as a cancellation charge.",
            (Kind.KEPT, "", 5000, ""),
        ),
    ],
)
def test_bill_22_and_23_the_page_saves_what_was_picked(
    client, signed_in, till, cancelled, typed, said, row
):
    person = signed_in()

    response = client.post(box_address(cancelled), OPENED | typed)

    assert response.url == page_of(cancelled)
    assert notices(response) == [said]
    saved = till.payments(cancelled)[-1]
    assert (saved.kind, saved.way, saved.amount, saved.reference) == row
    assert saved.made_by == person


def test_bill_23_the_page_moves_it_to_a_booking_that_was_picked(
    client, signed_in, till, dish, cancelled
):
    signed_in()
    due, booked = billed(till, dish, 14, 400), till.booked({dish: 1}, day=25)

    html = client.get(box_address(cancelled), headers=IN_A_BOX).text
    address = box_address(cancelled)
    typed = OPENED | {"choice": "move", "to": str(due.pk), "amount": "600"}
    response = client.post(address, typed)

    assert (
        f"{due.number}, Wedding, 14 Dec 2026, balance ₹600 {booked.number}, Wedding, 25 Dec 2026"
    ) in words(html)
    assert notices(response) == [f"₹600 is moved to booking {due.number}. ₹4,400 still waits."]
    assert till.balance(due) == 0
    # The same tap sent twice gets the same answer, though that booking takes no more by now.
    assert notices(client.post(address, typed))[-1] == notices(response)[0]
    assert till.waits(cancelled) == 4400


@pytest.mark.parametrize(
    ("typed", "problem"),
    [
        ({}, "Pick what happens to it."),
        ({"choice": "keep", "amount": ""}, "Type an amount."),
        ({"choice": "keep", "amount": "5000.01"}, "Only ₹5,000 waits, so it cannot be more."),
        ({"choice": "give_back", "way": ""}, "Pick how it was paid."),
        ({"choice": "give_back", "paid_on": "2026-12-13"}, "This day is still to come."),
        ({"choice": "move"}, "Pick the booking it goes to."),
        ({"choice": "move", "to": str(uuid.uuid7())}, "Pick the booking it goes to."),
        ({"choice": "move", "to": "x"}, "Pick the booking it goes to."),
    ],
)
def test_what_is_wrong_in_the_box_comes_back_and_nothing_is_saved(
    client, signed_in, till, dish, cancelled, typed, problem
):
    signed_in()
    till.booked({dish: 1})

    response = client.post(box_address(cancelled), OPENED | typed, headers=IN_A_BOX)

    assert response.status_code == 422
    assert problem in words(response.text)
    assert till.waits(cancelled) == 5000


def test_bill_16_a_box_left_open_past_midnight_asks_for_the_day_again(
    client, signed_in, till, cancelled
):
    signed_in()
    yesterday = {"opened_on": "2026-12-11", "paid_on": "2026-12-11", "choice": "give_back"}

    asked = client.post(box_address(cancelled), OPENED | yesterday, headers=IN_A_BOX)
    # Money that is kept has no day to pick, so nothing is asked.
    kept = client.post(box_address(cancelled), OPENED | yesterday | {"choice": "keep"})

    assert asked.status_code == 422
    assert "This page was opened on 11 Dec 2026. Today is 12 Dec 2026." in words(asked.text)
    assert notices(kept) == ["₹5,000 is kept, as a cancellation charge."]


def test_bill_20_an_old_box_brought_back_by_back_says_that_it_saved_nothing(
    client, signed_in, till, cancelled
):
    signed_in()
    address = box_address(cancelled)
    typed = OPENED | {"choice": "give_back", "amount": "2000"}
    client.post(address, typed)

    for other in ({"amount": "700"}, {"choice": "keep"}, {"way": "cash"}, {"choice": ""}):
        response = client.post(address, typed | other)
        assert notices(response)[-1].startswith("Nothing new was saved")
    till.take_back(till.payments(cancelled)[-1])
    assert notices(client.post(address, typed))[-1].startswith("Nothing new was saved")
    assert client.get(address).url == page_of(cancelled)
    assert till.waits(cancelled) == 5000


def test_the_box_leads_away_once_nothing_waits(client, signed_in, till, cancelled):
    signed_in()
    till.keep(cancelled, 5000)

    left = client.get(box_address(cancelled))
    assert left.url == page_of(cancelled)
    assert notices(left) == [f"Nothing waits on booking {cancelled.number} any more."]
    # Accounts shows nothing of money that is kept, so there the notice is the only word about it.
    assert client.get(box_address(cancelled, way_back="?from=accounts")).url == ACCOUNTS
    assert "Nothing waits on booking" in words(client.get(ACCOUNTS).text)
    refused = client.post(box_address(cancelled), OPENED | {"choice": "keep", "amount": "1"})
    assert refused.status_code == 422
    assert "Nothing waits on it any more." in words(refused.text)


# ---------------------------------------------------------------------------
# From Accounts and back


def test_from_accounts_every_box_leads_back_to_accounts(client, signed_in, till, dish, cancelled):
    signed_in()
    due = billed(till, dish, 14)

    html = client.get(ACCOUNTS).text
    door = re.search(rf"/bookings/{cancelled.pk}/money-to-give-back/[^\"]+", html)[0]
    bill = re.search(rf"/bookings/{due.pk}/final-bill/[^\"]+", html)[0]
    bill_page = client.get(bill).text
    pay = re.search(rf"/bookings/{due.pk}/add-payment/[^\"]+", bill_page)[0]

    for address in (door, bill, pay):
        assert address.endswith("?from=accounts")
    # Close leads there too, when the box is a page of its own.
    assert f'<a class="btn btn--icon" href="{ACCOUNTS}"' in client.get(pay).text
    paid = OPENED | {"amount": "1000", "more_amount": ""}
    assert client.post(pay, paid).url == ACCOUNTS
    assert client.post(door, OPENED | {"choice": "keep"}).url == ACCOUNTS
    assert till.balance(due) == till.waits(cancelled) == 0


def test_bill_24_a_bill_made_from_accounts_leads_back_there_once_it_is_paid(
    client, signed_in, till, dish
):
    """Through every step: the page of the bill to make, its question, a cancel, and the payment."""
    signed_in()
    booking = till.back({dish: 4})
    row = re.search(rf"/bookings/{booking.pk}/final-bill/[^\"]*", client.get(ACCOUNTS).text)[0]
    assert row.endswith("?from=accounts")

    def make():
        sent = boxes_of(client.get(row).text, "final-bill")
        assert client.post(row, sent | {"do": "save"}).url == row
        question = client.post(row, sent | {"do": "make"}).text
        # With no script, Close leads to the bill, and that page still knows where it came from.
        assert f'id="back-to-the-bill" method="post" action="{row}"' in question
        address = re.search(r'id="make-bill" method="post" action="([^"]+)"', question)[1]
        assert client.post(address, boxes_of(question, "make-bill")).url == row
        return client.get(row).text

    made = make()
    cancel = re.search(r'href="(/bookings/final-bills/[^"]+/cancel/[^"]*)"', made)[1]
    asked = client.get(cancel).text
    assert f'<a class="btn btn--icon" href="{row}"' in asked
    assert f'action="{cancel}"' in asked
    assert client.post(cancel, {"why": "amount", "note": ""}).url == row

    pay = re.search(rf"/bookings/{booking.pk}/add-payment/[^\"]+", make())[0]
    assert client.post(pay, OPENED | {"amount": "1000", "more_amount": ""}).url == ACCOUNTS
    assert till.balance(booking) == 0


def test_a_bill_opened_from_its_booking_never_leads_to_accounts(client, signed_in, till, dish):
    signed_in()
    booking = till.back({dish: 4})
    address = reverse("bills:final_bill", args=[booking.pk])

    assert "from=accounts" not in client.get(address).text
    till.bill(booking)
    assert "from=accounts" not in client.get(address).text


def test_the_way_back_is_one_known_word_and_never_an_address(client, signed_in, till, cancelled):
    signed_in()

    response = client.post(
        box_address(cancelled, way_back="?from=//example.com"), OPENED | {"choice": "keep"}
    )

    assert response.url == page_of(cancelled)


# ---------------------------------------------------------------------------
# On the booking's page


def money_card(client, booking):
    html = client.get(page_of(booking)).text
    start = html.index('aria-labelledby="money-title"')
    return html[html.rindex("<section", 0, start) : html.index("</section>", start)]


def test_bill_22_and_23_a_cancelled_booking_adds_up_to_nothing_once_all_is_done(
    client, signed_in, till, dish, cancelled
):
    signed_in()
    other = till.booked({dish: 1})
    before = money_card(client, cancelled)
    till.money_back(cancelled, cash(1000), day=11)
    till.move(cancelled, other, 1500)
    till.keep(cancelled, 2500)

    after = money_card(client, cancelled)

    assert "Paid on it ₹5,000" in words(before)
    assert "Give back, keep or move" in words(before)
    assert "/money-to-give-back/" in before
    assert (
        "Paid 5 Dec, Cash , correct it ₹5,000 Given back 11 Dec, Cash , correct it −₹1,000 "
        f"Moved to booking {other.number}, 12 Dec , correct it −₹1,500 "
        "Cancellation charge 12 Dec , correct it −₹2,500 Left on it ₹0"
    ) in words(after)
    assert "/money-to-give-back/" not in after
    assert f"Moved from booking {cancelled.number}, 12 Dec , correct it −₹1,500" in words(
        money_card(client, other)
    )


def test_role_40_the_office_sees_that_it_waits_and_has_no_door(client, signed_in, cancelled):
    signed_in(Role.OFFICE_STAFF)

    html = money_card(client, cancelled)

    assert "It waits in Accounts for the Owner or the Accountant." in words(html)
    assert "<a " not in html


@pytest.fixture
def passed(till, dish):
    """An estimate for yesterday that nobody booked, with 1,200.50 on it."""
    estimate = till.make({dish: 2}, day=11, now=at(9, 9))
    till.pay(estimate, cash("1200.50"), day=11)
    return till.saved(estimate)


def test_bill_22_money_on_an_estimate_whose_date_has_passed_is_said_on_every_page(
    client, signed_in, till, passed
):
    signed_in()

    listed_there = client.get(ACCOUNTS).text
    card_words = words(money_card(client, passed))
    box = client.get(box_address(passed), headers=IN_A_BOX).text
    keep = OPENED | {"amount": "1200.50", "choice": "keep"}
    forged = client.post(box_address(passed), keep)
    add_payment = re.search(r'href="([^"]+/add-payment/[^"]+)"', money_card(client, passed))[1]
    payment_box = client.get(add_payment, headers=IN_A_BOX).text

    assert f"11 Dec {till.customer.name} Wedding . Date passed Date passed ₹1,200.50" in card(
        listed_there, "give-back-title"
    )
    # Nothing is to pay on it, as on a cancelled one.
    assert "Paid 11 Dec, Cash , correct it ₹1,200.50 Paid on it ₹1,200.50" in card_words
    assert "Its date has passed and nobody booked it, so this money waits." in card_words
    assert card_words.endswith("Rent ₹500")
    assert "To pay" not in card_words
    assert "data-fill" not in payment_box
    assert "Give back or move" in card_words
    assert "Left on an estimate whose date has passed ₹1,200.50" in words(box)
    # It can still get a later day, so its money is kept only once it is cancelled.
    assert "Give it back Move it To keep it, the Owner or Office Staff cancel this" in words(box)
    assert f'href="{page_of(passed)}">Open the estimate' in box
    assert forged.status_code == 422
    assert till.waits(passed) == Decimal("1200.50")

    till.cancel(passed)
    assert "Give back, keep or move" in words(money_card(client, passed))
    kept = client.post(box_address(passed), keep)
    assert notices(kept) == ["₹1,200.50 is kept, as a cancellation charge."]
    after = words(money_card(client, passed))
    assert "Cancellation charge 12 Dec , correct it −₹1,200.50 Left on it ₹0" in after
    assert "waits" not in after
    assert "give-back-title" not in client.get(ACCOUNTS).text


@pytest.mark.parametrize(("day", "is_offered"), [(11, False), (12, True)])
def test_bill_22_add_payment_offers_the_rest_only_until_the_date_of_an_estimate_has_passed(
    client, signed_in, till, dish, day, is_offered
):
    """600 of 1,000 is paid. Nothing is to pay any more once the date has passed."""
    signed_in()
    estimate = till.make({dish: 4}, day=day, now=at(9, 9))
    till.pay(estimate, cash(600), day=9, now=at(9, 10))

    address = reverse("bills:add_payment", args=[estimate.pk, uuid.uuid7()])
    box = client.get(address, headers=IN_A_BOX).text

    assert ("₹400" in words(box)) == is_offered
    assert ("data-fill" in box) == is_offered


def test_book_22_the_box_calls_a_cancelled_estimate_an_estimate(
    client, signed_in, till, passed, cancelled
):
    signed_in()
    till.cancel(passed)

    for one, called in ((passed, "estimate"), (cancelled, "booking")):
        box = words(client.get(box_address(one), headers=IN_A_BOX).text)
        assert f"{till.customer.name}, {called} {one.number}" in box
        assert f"Left on a cancelled {called} ₹" in box
        assert f"a cancellation charge on this {called}." in box


def test_book_22_what_is_said_about_its_money_calls_it_an_estimate_too(
    client, signed_in, till, passed, cancelled
):
    signed_in()
    till.cancel(passed)

    for one, called in ((passed, "estimate"), (cancelled, "booking")):
        name = f"{called} {one.number}"
        (kept,), _now = till.keep(one, till.waits(one))
        box = words(client.get(correct_address(kept), headers=IN_A_BOX).text)
        nothing_waits = client.get(box_address(one))
        no_payment = client.get(reverse("bills:add_payment", args=[one.pk, uuid.uuid7()]))
        with pytest.raises(ValidationError) as refused:
            till.correct(till.payments(one)[0], why="cheque_back")

        assert f"{till.customer.name}, {name}" in box
        assert notices(nothing_waits)[-1] == f"Nothing waits on {name} any more."
        said = f"{name.capitalize()} is cancelled, so it takes no payment."
        assert notices(no_payment)[-1] == said
        assert f"Some of this money left {name} already." in refused.value.messages[0]


def test_role_40_the_office_sees_that_money_of_a_passed_estimate_waits(client, signed_in, passed):
    signed_in(Role.OFFICE_STAFF)

    html = money_card(client, passed)

    assert ("so this money waits. It waits in Accounts for the Owner or the Accountant.") in words(
        html
    )
    assert "/money-to-give-back/" not in html


def test_bill_21_a_booking_that_was_paid_too_much_leads_to_its_money(client, signed_in, till, dish):
    signed_in()
    booking = till.back({dish: 4})
    till.pay(booking, cash(1500))
    till.bill(booking)

    for address in (page_of(booking), reverse("bills:final_bill", args=[booking.pk])):
        html = client.get(address).text
        assert "/money-to-give-back/" in html
        assert "Give back or move" in words(html)
    said = words(client.get(page_of(booking)).text)
    assert "₹500 was paid above the bill, to give back or to move." in said


# ---------------------------------------------------------------------------
# Correct it


def correct_address(row, key=None):
    return reverse("bills:correct_taken", args=[row.pk, key or uuid.uuid7()])


def test_bill_26_what_was_kept_is_corrected_on_the_page(client, signed_in, till, cancelled):
    person = signed_in()
    (row,), _now = till.keep(cancelled, 5000)

    html = client.get(correct_address(row), headers=IN_A_BOX).text
    address = correct_address(row)
    missing = client.post(address, {"note": ""}, headers=IN_A_BOX)
    response = client.post(address, {"why": "decided", "note": "They asked"})
    again = client.post(address, {"why": "decided", "note": "They asked"})
    # Another tap with something else in the box, by the same form or by somebody else's.
    changed = client.post(address, {"why": "amount", "note": "They asked"})
    late = client.post(correct_address(row), {"why": "decided", "note": ""})

    said = words(html)
    assert "Saved as Cancellation charge, ₹5,000, 12 Dec 2026" in said
    # A cheque never came back from money that was kept.
    assert "The cheque came back" not in said
    assert missing.status_code == 422
    assert "Pick what was wrong." in words(missing.text)
    for answer in (response, again):
        assert answer.url == page_of(cancelled)
        assert notices(answer)[-1] == "Corrected. It counts no more, and is kept with why."
    for answer in (changed, late):
        assert notices(answer)[-1].startswith("Nothing was saved. ")
    marked = till.payments(cancelled)[-1]
    assert (marked.corrected_by, marked.corrected_note) == (person, "They asked")
    assert [one.amount for one in money_to_give_back(*till.place, NOW)] == [5000]
    card_words = words(money_card(client, cancelled))
    assert "Corrected. It was decided otherwise. They asked" in card_words


def test_bill_26_a_move_is_corrected_from_either_booking(client, signed_in, till, dish, cancelled):
    signed_in()
    other = till.booked({dish: 1})
    till.move(cancelled, other, 1500)
    (arrived,) = till.payments(other)

    html = client.get(correct_address(arrived), headers=IN_A_BOX).text
    response = client.post(correct_address(arrived), {"why": "amount", "note": ""})

    assert f"Saved as Moved from booking {cancelled.number}, ₹1,500" in words(html)
    assert "It counts no more on either booking." in words(html)
    assert response.url == page_of(other)
    assert (till.waits(cancelled), till.paid(other)) == (5000, 0)


@pytest.fixture
def above(till, dish):
    """A final bill of 1,000 with 1,500 paid."""
    booking = till.back({dish: 4}, day=14)
    till.pay(booking, cash(1500))
    till.bill(booking)
    return till.saved(booking)


def says_that_it_waits(client, row):
    """Whether the box says that the money waits again, or that it counts as paid again."""
    html = client.get(correct_address(row), headers=IN_A_BOX).text
    said = {
        one: f"It counts no more, and the money {how} again." in words(html)
        for one, how in ((True, "waits"), (False, "counts as paid"))
    }
    assert sum(said.values()) == 1
    return said[True]


def test_bill_26_the_box_says_that_money_waits_again_also_when_none_was_left(
    client, signed_in, till, passed, above, cancelled
):
    """All of it was given back or kept, so nothing waits while the box is open."""
    signed_in()
    waited = {one: till.waits(one) for one in (passed, above, cancelled)}
    taken = {one: till.money_back(one, cash(waited[one]))[0][0] for one in (passed, above)}
    taken[cancelled] = till.keep(cancelled, waited[cancelled])[0][0]
    assert [till.waits(one) for one in taken] == [0, 0, 0]

    for booking, row in taken.items():
        assert says_that_it_waits(client, row)
        client.post(correct_address(row), {"why": "decided", "note": ""})
        assert till.waits(booking) == waited[booking] > 0


def test_bill_26_the_box_says_that_money_waits_again_only_where_it_will(
    client, signed_in, till, passed, above
):
    signed_in()
    given = [till.money_back(one, cash(100))[0][0] for one in (passed, above)]

    before = [says_that_it_waits(client, row) for row in given]
    # The estimate gets a later day, and the bill is cancelled: nothing waits on either any more.
    till.change(passed, changes={"first_day": on(20), "last_day": on(20)})
    till.cancel_bill(till.the_bill(above))
    after = [says_that_it_waits(client, row) for row in given]

    assert (before, after) == ([True, True], [False, False])
    for row, booking, paid in zip(given, (passed, above), ("1200.50", 1500), strict=True):
        client.post(correct_address(row), {"why": "decided", "note": ""})
        assert (till.waits(booking), till.paid(booking)) == (0, Decimal(paid))


def test_bill_27_the_page_names_what_to_correct_first(client, signed_in, till, cancelled):
    signed_in()
    till.money_back(cancelled, cash(2000))
    (payment, _given) = till.payments(cancelled)

    response = client.post(
        reverse("bills:correct_payment", args=[payment.pk, uuid.uuid7()]),
        {"why": "cheque_back"},
        headers=IN_A_BOX,
    )

    assert response.status_code == 422
    assert "Correct that first: Given back 12 Dec, ₹2,000." in words(response.text)
    assert till.waits(cancelled) == 3000
