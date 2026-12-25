"""The boxes for a payment, the Money card on a booking's page, and what a cancel says about it
(docs/rules/bills.md; docs/rules/roles.md; BOOK-21).

The rules are tested at the services. Here: the pages, with htmx and without, and what each role
gets. It is Saturday 12 December 2026, 10 in the morning. The booking has a rent of 10,000.
"""

import re
import uuid
from datetime import UTC
from decimal import Decimal
from html import unescape

import pytest
from django.db import OperationalError
from django.urls import reverse
from django.utils import timezone

from apps.bills.forms import CorrectForm, PaymentForm
from apps.bills.models import Charge, Way
from apps.bills.permissions import PERMISSIONS
from apps.bills.services import save_charges
from apps.bills.tests.conftest import cash, cheque, upi
from apps.bookings.selectors import waiting_load
from apps.bookings.tests.conftest import NOW, at, on
from apps.core.tests.page_reader import boxes_of, notices
from apps.godown.services import mark_out
from apps.users.models import Role
from apps.users.sessions import SessionStore
from apps.users.tests.factories import MembershipFactory

IN_A_BOX = {"HX-Request": "true"}
#: A record's key in an address, whose digits are no amount.
KEY = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
MONEY_WORKERS = {Role.OWNER, Role.ACCOUNTANT}
#: ROLE-32 to ROLE-37, ROLE-40, ROLE-42 and ROLE-49.
MONEY_WORK = {
    "save_charges",
    "give_discount",
    "make_final_bill",
    "send_final_bill",
    "record_payment",
    "correct_payment",
    "cancel_final_bill",
    "give_money_back",
    "see_accounts",
}

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def signed_in(client, desk):
    """Signs this browser in as a person of this branch with this role."""

    def sign_in(role=Role.ACCOUNTANT):
        member = MembershipFactory(branch=desk.branch, role=role)
        client.force_login(member.user)
        return member.user

    return sign_in


def page_of(booking):
    return reverse("bookings:booking", args=[booking.pk])


def pay_address(booking, key=None):
    return reverse("bills:add_payment", args=[booking.pk, key or uuid.uuid7()])


def correct_address(payment, key=None):
    return reverse("bills:correct_payment", args=[payment.pk, key or uuid.uuid7()])


def words(html):
    return unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def money_card(client, booking):
    """The HTML of the Money card."""
    html = client.get(page_of(booking)).text
    start = html.index('aria-labelledby="money-title"')
    return html[html.rindex("<section", 0, start) : html.index("</section>", start)]


#: What the box sends when 5,000 was paid by UPI today.
TYPED = {
    "opened_on": "2026-12-12",
    "amount": "5000",
    "way": "upi",
    "reference": "",
    "more_amount": "",
    "more_reference": "",
    "paid_on": "2026-12-12",
}


# ---------------------------------------------------------------------------
# Who may do what


def test_role_32_to_37_40_42_and_49_the_owner_and_the_accountant_do_the_money_work():
    assert PERMISSIONS == dict.fromkeys(MONEY_WORK, MONEY_WORKERS)


@pytest.mark.parametrize("role", [Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF])
def test_role_18_and_36_and_37_the_money_card_shows_each_role_its_own_doors(
    client, signed_in, desk, booking, role
):
    signed_in(role)
    desk.pay(booking, upi(4000), day=10)

    html = money_card(client, booking)

    may_work = role in MONEY_WORKERS
    assert ("/add-payment/" in html) == may_work
    assert ("/correct/" in html) == may_work
    assert "Rent ₹10,000 Paid 10 Dec, UPI" in words(html)
    assert "To pay so far ₹6,000" in words(html)


def test_role_18_the_godown_manager_gets_no_word_about_a_payment(client, signed_in, desk, booking):
    signed_in(Role.GODOWN_MANAGER)
    desk.pay(booking, upi(4321))

    html = client.get(page_of(booking)).text

    main = KEY.sub("", html[html.index("<main") : html.index("</main>")])
    assert not re.search(r"4,?321|paid|payment|to pay|₹|&#8377;|money", main, re.I)


# ---------------------------------------------------------------------------
# The Money card


def test_the_money_card_adds_up_downwards(client, signed_in, desk, booking):
    signed_in()
    before = words(money_card(client, booking))
    desk.pay(booking, upi("1500.50"), day=11)
    desk.pay(booking, cash(2000), day=5)

    said = words(money_card(client, booking))

    # With no payment the rent is the whole of it.
    assert before == "Money Add payment Rent ₹10,000 Add extra charges"
    assert (
        "Money Add payment Rent ₹10,000 Paid 5 Dec, Cash , correct it −₹2,000 "
        "Paid 11 Dec, UPI , correct it −₹1,500.50 To pay so far ₹6,499.50"
    ) in said


def test_bill_18_more_than_the_rent_says_how_much_above(client, signed_in, desk, booking):
    signed_in()
    desk.pay(booking, cash(12000))

    said = words(money_card(client, booking))

    assert "Paid above the rent ₹2,000" in said
    assert "To pay" not in said


def test_bill_19_the_page_keeps_the_wrong_one_with_who_when_and_why(
    client, signed_in, desk, booking
):
    signed_in(Role.OFFICE_STAFF)
    who = desk.person.shown_name()
    (payment,), _now = desk.pay(booking, cheque(4000, "000123"), day=10)
    desk.correct(payment, why="cheque_back", note="No money in the bank", now=at(12, 11))

    html = money_card(client, booking)
    said = words(html)

    assert "Show who typed them, 1 corrected" in said.replace(" ,", ",")
    assert (
        f"{who}, 12 Dec 2026, 10:00 AM Paid 10 Dec 2026, Cheque, ₹4,000, 000123 "
        f"Corrected. The cheque came back. No money in the bank {who}, 12 Dec 2026, 11:00 AM"
    ) in said
    # It counts in nothing: only the rent is left as a sum.
    assert words(html[: html.index("<details")]) == "Money Rent ₹10,000"


def test_book_21_a_cancelled_one_says_what_was_paid_and_takes_no_more(
    client, signed_in, desk, booking
):
    signed_in()
    desk.pay(booking, upi(4000))
    desk.cancel(booking)

    html = money_card(client, booking)

    # The rent is not owed, so it stands outside the sum.
    said = words(html)
    assert "Money Paid 12 Dec, UPI , correct it ₹4,000 Paid on it ₹4,000" in said
    assert "Rent, before it was cancelled ₹10,000" in said
    assert "To pay" not in words(html)
    assert "/add-payment/" not in html
    # What was typed wrong can still be corrected.
    assert "/correct/" in html


def test_book_21_a_cancelled_one_with_saved_charges_never_says_that_something_is_to_pay(
    client, signed_in, desk, booking
):
    signed_in()
    save_charges(*desk.place, booking.pk, charges={Charge.TRANSPORT: Decimal(1500)})
    (payment,), _now = desk.pay(booking, cash(500))
    desk.cancel(booking)
    before = "Rent, before it was cancelled ₹10,000 Extra charges, before it was cancelled ₹1,500"

    paid = words(money_card(client, booking))
    assert "Money Paid 12 Dec, Cash , correct it ₹500 Paid on it ₹500" in paid
    assert before in paid

    # The same once nothing counts any more.
    desk.correct(payment, why="cheque_back")
    said = words(money_card(client, booking))
    assert before in said
    for one in (paid, said):
        assert not re.search("to pay|paid above|balance", one, re.I)
    assert "Paid on it" not in said


def test_book_21_a_cancelled_one_with_nothing_paid_says_only_what_it_came_to(
    client, signed_in, desk
):
    signed_in()
    fountain = {"name": "Fountain", "lender": "Lotus Events", "pieces": 1}
    fountain |= {"rent": Decimal(50), "cost": Decimal("1222.22")}
    booking = desk.booked(
        {desk.item(100, rent=Decimal("250.00")): 8}, borrowed={uuid.uuid7(): fountain}
    )
    save_charges(*desk.place, booking.pk, charges={Charge.TRANSPORT: Decimal(1500)})
    desk.cancel(booking)

    # Each figure is there from which the last one is worked out.
    assert words(money_card(client, booking)) == (
        "Money Rent, before it was cancelled ₹2,050 "
        "Extra charges, before it was cancelled ₹1,500 "
        "Cost of what is borrowed ₹1,222.22 Rent and charges less this cost ₹2,327.78"
    )


# ---------------------------------------------------------------------------
# Add payment


def test_the_box_opens_with_the_usual_answers_and_offers_the_whole_rent(
    client, signed_in, desk, booking
):
    signed_in()

    response = client.get(pay_address(booking), headers=IN_A_BOX)

    html = response.text
    assert "<html" not in html
    boxes = boxes_of(html, "payment")
    boxes.pop("csrfmiddlewaretoken")
    assert boxes == TYPED | {"amount": ""}
    assert 'max="2026-12-12"' in html
    assert 'data-fill-with="10000"' in html
    assert "The whole rent, ₹10,000" in words(html)
    assert '<details class="second-way">' in html


def test_the_box_offers_the_rest_after_a_first_payment_and_nothing_when_all_is_paid(
    client, signed_in, desk, booking
):
    signed_in()
    desk.pay(booking, cash("2000.50"))

    first = client.get(pay_address(booking)).text
    desk.pay(booking, cash("7999.50"))
    second = client.get(pay_address(booking)).text

    assert 'data-fill-with="7999.50"' in first
    assert "The rest, ₹7,999.50" in words(first)
    assert "data-fill" not in second


@pytest.mark.parametrize("headers", [{}, IN_A_BOX])
def test_bill_14_a_payment_is_saved_and_said_in_words(client, signed_in, desk, booking, headers):
    person = signed_in()

    response = client.post(pay_address(booking), TYPED | {"reference": "A1"}, headers=headers)

    where = response["HX-Redirect"] if headers else response.url
    assert where == page_of(booking)
    assert notices(response) == ["Saved. UPI ₹5,000."]
    (payment,) = desk.payments(booking)
    assert (payment.way, payment.amount, payment.reference) == (Way.UPI, 5000, "A1")
    assert (payment.paid_on, payment.made_by) == (on(12), person)


def test_bill_15_a_payment_in_two_ways_is_saved_as_two(client, signed_in, desk, booking):
    signed_in()
    mixed = TYPED | {"amount": "2000", "way": "cash", "more_amount": "3000", "more_way": "upi"}

    response = client.post(pay_address(booking), mixed | {"more_reference": "A1"})

    assert notices(response) == ["Saved. Cash ₹2,000 and UPI ₹3,000."]
    assert [(row.way, row.amount, row.reference) for row in desk.payments(booking)] == [
        (Way.CASH, 2000, ""),
        (Way.UPI, 3000, "A1"),
    ]


@pytest.mark.parametrize(
    ("typed", "problem"),
    [
        ({"amount": ""}, "Type an amount."),
        ({"amount": "2,95"}, "with no commas"),
        ({"amount": "0"}, "Type an amount above zero."),
        ({"amount": "-5"}, "Type an amount above zero."),
        ({"amount": "1.005"}, "at most 10 digits before the point and 2 after"),
        ({"way": ""}, "Pick how it was paid."),
        ({"way": "gold"}, "Pick how it was paid."),
        ({"paid_on": ""}, "Pick the date."),
        ({"paid_on": "2026-12-13"}, "This day is still to come."),
        ({"paid_on": "0026-12-12"}, "Check the year."),
        ({"more_amount": "3000"}, "Pick how it was paid."),
        ({"more_amount": "3000", "more_way": "upi"}, "Both are the same way."),
        ({"more_way": "cash"}, "Type how much, or 0"),
        ({"more_reference": "A1"}, "Type how much, or 0"),
        ({"more_amount": "x", "more_way": "cash"}, "with no commas"),
    ],
)
def test_what_is_wrong_comes_back_beside_its_box_and_nothing_is_saved(
    client, signed_in, desk, booking, typed, problem
):
    signed_in()

    response = client.post(pay_address(booking), TYPED | typed, headers=IN_A_BOX)

    assert response.status_code == 422
    assert problem in words(response.text)
    # A second part with something in it is open, so its error is seen.
    is_open = '<details class="second-way" open>' in response.text
    assert is_open == any(name.startswith("more") for name in typed)
    assert desk.payments(booking) == []


def test_bill_15_a_second_part_of_0_is_taken_back(client, signed_in, desk, booking):
    signed_in()

    client.post(pay_address(booking), TYPED | {"more_amount": "0", "more_way": "upi"})

    assert [(row.way, row.amount) for row in desk.payments(booking)] == [(Way.UPI, 5000)]


def test_bill_16_a_page_left_open_past_midnight_asks_for_the_date_again(
    client, signed_in, desk, booking
):
    signed_in()
    yesterday = {"opened_on": "2026-12-11", "paid_on": "2026-12-11"}

    asked = client.post(pay_address(booking), TYPED | yesterday, headers=IN_A_BOX)

    assert asked.status_code == 422
    assert "This page was opened on 11 Dec 2026. Today is 12 Dec 2026." in words(asked.text)
    # The box is at today, the amount stays, and the next send counts as asked.
    assert 'name="paid_on" value="2026-12-12"' in asked.text
    assert 'name="opened_on" value="2026-12-12"' in asked.text
    assert 'value="5000"' in asked.text
    assert desk.payments(booking) == []
    # A day that the person picked is theirs, also on an old page.
    client.post(pay_address(booking), TYPED | {"opened_on": "2026-12-11", "paid_on": "2026-12-10"})
    client.post(pay_address(booking), TYPED | {"opened_on": "no day", "paid_on": "2026-12-11"})
    assert [row.paid_on for row in desk.payments(booking)] == [on(10), on(11)]


def test_bill_16_just_after_midnight_in_india_the_box_is_at_the_new_day(
    client, signed_in, desk, booking, monkeypatch
):
    # As the real clock says it: the day before, seven in the evening.
    monkeypatch.setattr(timezone, "now", lambda: at(13, 0, 30).astimezone(UTC))
    signed_in()
    address = pay_address(booking)

    boxes = boxes_of(client.get(address, headers=IN_A_BOX).text, "payment")
    client.post(address, boxes | {"amount": "5000"})

    assert (boxes["paid_on"], boxes["opened_on"]) == ("2026-12-13", "2026-12-13")
    assert [row.paid_on for row in desk.payments(booking)] == [on(13)]


def test_bill_20_the_same_tap_sent_twice_gets_the_same_answer_also_after_midnight(
    client, signed_in, desk, booking, monkeypatch
):
    signed_in()
    mixed = TYPED | {"way": "cash", "more_amount": "3000", "more_way": "upi"}
    address = pay_address(booking)
    client.post(address, mixed)
    monkeypatch.setattr(timezone, "now", lambda: at(13, 0, 1))

    again = client.post(address, mixed)

    assert notices(again)[-1] == "Saved. Cash ₹5,000 and UPI ₹3,000."
    assert desk.paid(booking) == 8000


def test_an_error_after_the_save_never_says_that_nothing_was_saved(
    client, signed_in, desk, booking, monkeypatch
):
    """The payment is kept before the answer is written. When the database goes away in that moment,
    a person who reads "Nothing was saved" types it a second time (docs/DESIGN.md, Weak signal)."""
    signed_in()
    client.raise_request_exception = False
    address = pay_address(booking)

    def gone(session, must_create=False):
        raise OperationalError("the connection is closed")

    with monkeypatch.context() as broken:
        broken.setattr(SessionStore, "save", gone)
        failed = client.post(address, TYPED)

    assert failed.status_code == 500
    assert desk.paid(booking) == 5000
    assert "If you were saving something, look first if it was saved." in words(failed.text)
    assert "Nothing was saved" not in failed.text
    # The same form again is safe.
    client.post(address, TYPED)
    assert desk.paid(booking) == 5000


def test_an_old_form_brought_back_by_back_says_that_it_saved_nothing(
    client, signed_in, desk, booking
):
    signed_in()
    address = pay_address(booking)
    client.post(address, TYPED)

    changed = [
        client.post(address, TYPED | other)
        for other in ({"amount": "700"}, {"paid_on": "2026-12-11"}, {"reference": "A1"})
    ]
    desk.correct(desk.payments(booking)[0], upi(400))
    corrected = client.post(address, TYPED)

    for response in (*changed, corrected):
        assert notices(response)[-1].startswith("Nothing new was saved")
        assert response.url == page_of(booking)
    assert client.get(address).url == page_of(booking)
    assert desk.paid(booking) == 400


def test_bill_14_a_booking_cancelled_meanwhile_takes_no_payment(client, signed_in, desk, booking):
    signed_in()
    desk.cancel(booking)

    refused = client.post(pay_address(booking), TYPED, headers=IN_A_BOX)

    assert refused.status_code == 422
    assert "It is cancelled, so it takes no payment." in words(refused.text)
    left = client.get(pay_address(booking))
    assert left.url == page_of(booking)
    assert notices(left) == [f"Booking {booking.number} is cancelled, so it takes no payment."]


# ---------------------------------------------------------------------------
# Correct a payment


@pytest.fixture
def wrong(desk, booking):
    (payment,), _now = desk.pay(booking, cash("5000.50", "Slip 4"), day=11)
    return payment


def test_bill_19_the_box_opens_with_what_was_saved(client, signed_in, desk, wrong):
    signed_in()

    html = client.get(correct_address(wrong), headers=IN_A_BOX).text

    said = words(html)
    assert "Saved as Cash ₹5,000.50, 11 Dec 2026, Slip 4" in said
    assert f"Typed by {desk.person.shown_name()}, 12 Dec 2026, 10:00 AM" in said
    # No reason is picked for anybody.
    boxes = boxes_of(html, "correct")
    boxes.pop("csrfmiddlewaretoken")
    assert boxes == {name: value for name, value in AS_SAVED.items() if name != "opened_on"}
    # The usual answer of a new payment is no answer here.
    assert "data-fill" not in html
    assert html.count("correct__taken-off") == 3


#: What the box sends when nothing in it was changed yet.
AS_SAVED = TYPED | {
    "amount": "5000.50",
    "way": "cash",
    "reference": "Slip 4",
    "paid_on": "2026-12-11",
    "note": "",
}


def test_bill_19_a_payment_is_corrected_and_said_in_words(client, signed_in, desk, booking, wrong):
    person = signed_in()

    response = client.post(
        correct_address(wrong), AS_SAVED | {"why": "amount", "amount": "500", "note": "Slip"}
    )

    assert response.url == page_of(booking)
    assert notices(response) == ["Corrected. Cash ₹500 counts now."]
    kept, right = desk.payments(booking)
    assert (kept.corrected_by, kept.corrected_note) == (person, "Slip")
    assert (right.amount, right.reference, right.paid_on) == (500, "Slip 4", on(11))


def test_bill_19_for_a_cheque_that_came_back_nothing_in_the_hidden_boxes_counts(
    client, signed_in, desk, booking, wrong
):
    signed_in()
    hidden = {"amount": "abc", "way": "", "paid_on": "", "more_amount": "7"}

    response = client.post(correct_address(wrong), AS_SAVED | hidden | {"why": "cheque_back"})

    assert notices(response) == ["Corrected. It counts no more, and is kept with why."]
    assert desk.paid(booking) == 0
    assert len(desk.payments(booking)) == 1


@pytest.mark.parametrize(
    ("typed", "problem"),
    [
        ({"amount": "600"}, "Pick what was wrong."),
        ({"why": "amount"}, "This is what was saved already."),
        ({"why": "amount", "amount": ""}, "Type an amount."),
        ({"why": "date", "paid_on": "2026-12-13"}, "This day is still to come."),
        ({"why": "way", "more_amount": "5"}, "Pick how it was paid."),
    ],
)
def test_a_correction_that_is_not_right_comes_back_and_nothing_changes(
    client, signed_in, desk, booking, wrong, typed, problem
):
    signed_in()

    response = client.post(correct_address(wrong), AS_SAVED | typed, headers=IN_A_BOX)

    assert response.status_code == 422
    assert problem in words(response.text)
    assert desk.paid(booking) == Decimal("5000.50")


def test_bill_20_a_correction_sent_twice_gets_the_same_answer(
    client, signed_in, desk, booking, wrong
):
    signed_in()
    address, typed = correct_address(wrong), AS_SAVED | {"why": "amount", "amount": "500"}
    client.post(address, typed)

    again = client.post(address, typed)
    changed = [
        client.post(address, typed | other)
        for other in ({"amount": "700"}, {"why": "way"}, {"note": "Slip"})
    ]
    desk.correct(desk.payments(booking)[1], cash(50))
    too_late = client.post(address, typed)

    assert notices(again)[-1] == "Corrected. Cash ₹500 counts now."
    for response in (*changed, too_late):
        assert notices(response)[-1].startswith("Nothing was saved. ")
    assert desk.paid(booking) == 50


def test_bill_19_one_corrected_by_somebody_else_says_who(client, signed_in, desk, booking, wrong):
    signed_in()
    desk.correct(wrong, cash(500), now=at(12, 11))
    said = (
        f"Nothing was saved. {desk.person.shown_name()} corrected this payment already, "
        "on 12 Dec 2026, 11:00 AM."
    )

    opened = client.get(correct_address(wrong))
    sent = client.post(correct_address(wrong), AS_SAVED | {"why": "amount", "amount": "9"})

    for response in (opened, sent):
        assert response.url == page_of(booking)
        assert notices(response)[-1] == said
    assert desk.paid(booking) == 500


def test_the_form_that_corrects_has_the_boxes_of_a_payment_and_no_more():
    assert set(CorrectForm.base_fields) == {*PaymentForm.base_fields, "why", "note"}


# ---------------------------------------------------------------------------
# Cancelling a booking that was paid on


@pytest.mark.parametrize("role", [Role.OWNER, Role.OFFICE_STAFF])
def test_book_21_the_person_who_cancels_is_told_what_was_paid(
    client, signed_in, desk, booking, role
):
    signed_in(role)
    desk.pay(booking, cash(2000), upi("500.50"))
    address = reverse("bookings:cancel", args=[booking.pk])

    box = words(client.get(address, headers=IN_A_BOX).text)
    response = client.post(address, {"why": "called_off", "note": ""})

    assert "₹2,500.50 was paid on it. It waits in Accounts for the Owner or the Accountant." in box
    assert notices(response) == [
        "Cancelled. It is kept, with why. ₹2,500.50 was paid on it, and waits in Accounts for the "
        "Owner or the Accountant."
    ]


def test_book_21_with_nothing_paid_a_cancel_says_nothing_about_money(
    client, signed_in, desk, booking
):
    signed_in(Role.OFFICE_STAFF)
    (payment,), _now = desk.pay(booking, cash(2000))
    # A payment that was typed on the wrong booking counts in nothing.
    desk.correct(payment, why="other_booking")
    address = reverse("bookings:cancel", args=[booking.pk])

    box = words(client.get(address, headers=IN_A_BOX).text)
    response = client.post(address, {"why": "called_off", "note": ""})

    assert "paid" not in box
    assert notices(response) == ["Cancelled. It is kept, with why."]


def test_paper_11_and_12_no_payment_is_on_a_paper_of_the_godown(client, signed_in, desk, booking):
    """The other amounts are marked in apps/godown/tests/test_loading_sheet.py, which may not know
    about payments (docs/ARCHITECTURE.md, Layers)."""
    desk.pay(booking, cash("7177.71", reference="Marked reference"))
    signed_in(Role.OWNER)
    papers = [client.get(reverse("godown:loading_sheet", args=[booking.pk])).text]
    load = waiting_load(*desk.place, booking)
    mark_out(*desk.place, booking.pk, desk.person, mark=load.mark, now=NOW)
    papers.append(client.get(reverse("godown:delivery_list", args=[booking.pk])).text)

    for html in papers:
        paper = html[html.index('<article class="paper"') : html.index("</article>")]
        assert str(booking.number) in paper
        assert not re.search(r"7,?177|Marked reference|\b(paid|payment|balance)\b", paper, re.I)
