"""The page of the final bill with its boxes, its place on a booking's page, and the box Found
(docs/rules/bills.md; docs/rules/roles.md; GODOWN-21).

The rules are tested at the services. Here: the pages, with htmx and without, and what each role
gets. It is Saturday 12 December 2026, 10 in the morning. The booking has a rent of 10,000, and 2
missing dishes for 6,400.
"""

import re
import uuid
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.bills.forms import BillForm
from apps.bills.models import Charge, RoundTo
from apps.bills.selectors import saved_charges
from apps.bills.tests.conftest import cash
from apps.bills.tests.test_payment_pages import IN_A_BOX, notices
from apps.bookings.models import Status
from apps.bookings.tests.conftest import NOW
from apps.core.tests.page_reader import boxes_of, main_of, without_random_digits, words
from apps.users.models import Role
from apps.users.roles import PERMISSIONS
from apps.users.tests.factories import MembershipFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def signed_in(client, till):
    def sign_in(role=Role.ACCOUNTANT):
        member = MembershipFactory(branch=till.branch, role=role)
        client.force_login(member.user)
        return member.user

    return sign_in


@pytest.fixture
def dish(till):
    return till.item(100, name="Chafing dish", rent=Decimal("250.00"))


@pytest.fixture
def booking(till, dish):
    return till.back({dish: 40}, {"Chafing dish": (38, 0)})


def bill_page(booking):
    return reverse("bills:final_bill", args=[booking.pk])


def booking_page(booking):
    return reverse("bookings:booking", args=[booking.pk])


def make_address(booking, key=None):
    return reverse("bills:make_final_bill", args=[booking.pk, key or uuid.uuid7()])


def typed_on(client, booking, **typed):
    """What the page would send, with these boxes typed over."""
    return boxes_of(client.get(bill_page(booking)).text, "final-bill") | typed


def asked(client, booking, headers=IN_A_BOX, **typed):
    """The answer to Make the final bill, which asks first."""
    sent = typed_on(client, booking, **typed) | {"do": "make"}
    return client.post(bill_page(booking), sent, headers=headers)


# ---------------------------------------------------------------------------
# The form


def test_bill_3_the_page_shows_every_part_and_the_total(client, signed_in, till, booking):
    signed_in()
    till.charge(booking, transport=1500)
    till.pay(booking, cash(2000))

    html = client.get(bill_page(booking)).text
    said = words(main_of(html))

    assert "Rent 40 pieces in 1 item 10,000" in said
    assert "2 Chafing dish Missing, ₹3,200 a piece 6,400" in said
    assert "Final bill ₹17,900 Paid −₹2,000 Balance ₹15,900" in said
    boxes = boxes_of(html, "final-bill")
    assert (boxes["transport"], boxes["initial-transport"]) == ("1500", "1500")
    assert (boxes["washing"], boxes["discount"]) == ("", "")
    # Nothing to round, so nothing to pick.
    assert "round_to" not in html


def test_the_rent_says_how_many_pieces_in_how_many_items(client, signed_in, till, dish):
    signed_in()
    tray = till.item(10, name="Tray")

    for pieces, said in (
        ({dish: 1}, "Rent 1 piece in 1 item"),
        ({dish: 30, tray: 5}, "Rent 35 pieces in 2 items"),
    ):
        html = client.get(bill_page(till.back(pieces))).text
        assert said in words(main_of(html))


def test_bill_2_the_server_adds_up_while_a_person_types_and_saves_nothing(
    client, signed_in, till, booking
):
    signed_in()
    sent = typed_on(client, booking, washing="400", discount="37", round_to="down", do="look")

    answer = client.post(bill_page(booking), sent, headers=IN_A_BOX)

    said = words(answer.text)
    assert "₹16,760 None ₹16,770" in said
    assert "Final bill ₹16,760" in said
    # Only the sums: never a box that somebody types in.
    assert "washing" not in answer.text
    assert re.findall(r'value="(\w+)" checked', answer.text) == ["down"]
    assert saved_charges(*till.place, booking) == {}


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ({"transport": "2,95"}, "Transport: Type the amount in numbers"),
        ({"setup": "-5"}, "Setup: An amount cannot be negative."),
        ({"discount": "16400.01"}, "The discount can be at most ₹16,400, all of the bill."),
    ],
)
def test_while_a_box_is_wrong_the_answer_says_which_and_shows_no_total(
    client, signed_in, booking, typed, said
):
    signed_in()

    answer = client.post(
        bill_page(booking), typed_on(client, booking, **typed) | {"do": "look"}, headers=IN_A_BOX
    )

    assert answer.status_code == 200
    assert said in words(answer.text)
    assert "bill-total" not in answer.text


@pytest.mark.parametrize("do", ["save", "make"])
def test_a_wrong_box_comes_back_beside_its_error_and_nothing_is_saved(
    client, signed_in, till, booking, do
):
    signed_in()
    sent = typed_on(client, booking, transport="1500", washing="4,00", do=do)

    answer = client.post(bill_page(booking), sent, headers=IN_A_BOX)

    assert answer.status_code == 422
    assert "HX-Retarget" not in answer
    assert 'id="id_washing_error"' in answer.text
    back = boxes_of(answer.text, "final-bill")
    assert (back["transport"], back["washing"], back["initial-transport"]) == ("1500", "4,00", "")
    assert saved_charges(*till.place, booking) == {}


def test_bill_5_too_much_discount_is_said_beside_its_box(client, signed_in, till, booking):
    signed_in()

    answer = asked(client, booking, discount="99999")

    assert answer.status_code == 422
    assert "all of the bill" in answer.text
    assert 'id="id_discount_error"' in answer.text


@pytest.mark.parametrize("headers", [{}, IN_A_BOX])
def test_bill_4_save_the_charges_makes_no_bill(client, signed_in, till, booking, headers):
    signed_in()
    sent = typed_on(client, booking, transport="1500", do="save")

    answer = client.post(bill_page(booking), sent, headers=headers)

    assert (answer["HX-Redirect"] if headers else answer.url) == bill_page(booking)
    assert notices(answer) == ["The charges are saved. The final bill is not made yet."]
    assert saved_charges(*till.place, booking) == {Charge.TRANSPORT: 1500}
    assert till.bills(booking) == []


def test_bill_4_a_typed_discount_is_not_kept_and_the_page_says_so(client, signed_in, till, booking):
    signed_in()
    sent = typed_on(client, booking, discount="50", do="save")

    answer = client.post(bill_page(booking), sent)

    assert notices(answer) == [
        "No charge changed, so nothing was saved.",
        "The discount and the round-off are not kept. Type them when you make the bill.",
    ]


def test_bill_4_two_people_with_the_page_open_never_undo_each_other(
    client, signed_in, till, booking
):
    signed_in()
    old = typed_on(client, booking, washing="400", do="save")
    till.charge(booking, transport=1500)

    client.post(bill_page(booking), old)

    assert saved_charges(*till.place, booking) == {Charge.TRANSPORT: 1500, Charge.WASHING: 400}


def test_bill_4_before_it_is_back_there_are_only_the_charges(client, signed_in, till, dish):
    signed_in()
    booking = till.booked({dish: 40})

    html = client.get(bill_page(booking)).text

    assert "<h1>Extra charges</h1>" in html
    assert "Rent and charges ₹10,000" in words(html)
    assert "Make the final bill" not in html
    boxes = boxes_of(html, "final-bill")
    assert "discount" not in boxes
    client.post(bill_page(booking), boxes | {"transport": "1500", "do": "save"})
    assert saved_charges(*till.place, booking) == {Charge.TRANSPORT: 1500}


def test_bill_4_a_page_from_before_it_was_back_still_saves_its_charges(
    client, signed_in, till, dish
):
    signed_in()
    booking = till.booked({dish: 40})
    old = typed_on(client, booking, transport="1500", do="save")
    till.leaves(booking)
    till.counted(booking)

    answer = client.post(bill_page(booking), old)

    assert notices(answer) == ["The charges are saved. The final bill is not made yet."]
    assert saved_charges(*till.place, booking) == {Charge.TRANSPORT: 1500}


def test_bill_7_make_is_refused_before_it_is_back_whatever_is_sent(client, signed_in, till, dish):
    signed_in()
    booking = till.booked({dish: 40})

    answer = asked(client, booking)
    assert answer.status_code == 422
    client.post(make_address(booking), {**typed_on(client, booking), "seen": ""})

    assert till.bills(booking) == []


def test_an_estimate_and_a_cancelled_booking_have_no_such_page(client, signed_in, till, dish):
    signed_in()
    cancelled = till.booked({dish: 1})
    till.cancel(cancelled)

    for booking in (till.make({dish: 1}), cancelled):
        assert client.get(bill_page(booking)).url == booking_page(booking)


def test_bill_9_the_page_names_what_has_no_price_with_the_way_to_it(client, signed_in, till):
    signed_in()
    lamp = till.item(20, name="Brass lamp", purchase_price=None)
    booking = till.back({lamp: 5}, {"Brass lamp": (4, 0)})

    html = client.get(bill_page(booking)).text

    assert "No price yet: Brass lamp. Type what one costs first." in words(html)
    # What has no price is in no sum, so the sum is not called the final bill.
    assert "So far ₹900" in words(html)
    assert reverse("stock:item", args=[lamp.pk]) in html
    assert re.search(r'value="make" disabled', html)
    assert asked(client, booking).status_code == 422
    assert till.bills(booking) == []


def test_bill_9_a_borrowed_piece_is_told_from_our_own_item_of_that_name(client, signed_in, till):
    """Borrow on a short line gives the item's own name, so this is the usual case."""
    signed_in()
    lamp = till.item(20, name="Brass lamp", purchase_price=Decimal(5500))
    theirs = {"name": "Brass lamp", "lender": "Lotus Events", "pieces": 5, "rent": Decimal(250)}
    # One of each did not come back.
    booking = till.back({lamp: 5}, {"Brass lamp": (4, 0)}, borrowed={uuid.uuid7(): theirs})

    said = words(client.get(bill_page(booking)).text)

    assert "1 Brass lamp Missing, ₹5,500 a piece 5,500" in said
    assert "1 Brass lamp Missing, borrowed from Lotus Events No price yet" in said
    assert "No price yet: Brass lamp, borrowed. Type what one costs first." in said


# ---------------------------------------------------------------------------
# The question, and the bill


@pytest.mark.parametrize("headers", [{}, IN_A_BOX])
def test_bill_8_it_asks_first_with_the_total_and_what_it_does(
    client, signed_in, till, booking, headers
):
    signed_in()

    answer = asked(client, booking, headers, transport="1500", discount="7", round_to="down")

    assert answer.status_code == 200
    # Over the page with htmx, and as a page of its own without.
    assert answer.headers.get("HX-Retarget") == "#box"
    assert ("<html" in answer.text) == (not headers)
    said = words(answer.text)
    assert (
        "Rent ₹10,000 Transport ₹1,500 Missing and broken ₹6,400 Discount −₹7 Round-off −₹3 "
        "Final bill ₹17,890"
    ) in said
    assert "The missing and broken pieces are charged, and leave the stock." in said
    assert till.bills(booking) == []


@pytest.mark.parametrize("headers", [{}, IN_A_BOX])
def test_bill_7_and_8_the_answer_yes_makes_what_was_shown(
    client, signed_in, till, booking, headers
):
    person = signed_in()
    question = asked(client, booking, transport="1500", discount="7", round_to="down").text
    address = re.search(r'action="([^"]+/make/)"', question)[1]
    sent = boxes_of(question, "make-bill")

    answer = client.post(address, sent, headers=headers)

    assert (answer["HX-Redirect"] if headers else answer.url) == bill_page(booking)
    assert notices(answer) == ["Final bill 26-27/0001 is made."]
    bill = till.the_bill(booking)
    assert (till.total(bill), bill.discount, bill.made_by) == (17890, 7, person)
    assert saved_charges(*till.place, booking) == {Charge.TRANSPORT: 1500}
    # The same tap sent twice gets the same answer.
    assert notices(client.post(address, sent))[-1] == "Final bill 26-27/0001 is made."
    assert len(till.bills(booking)) == 1


def test_role_33_a_discount_and_a_round_off_count_only_from_who_may_give_them(
    client, signed_in, till, booking, monkeypatch
):
    """The server asks, whatever a page sends. Today both roles that open the page may."""
    signed_in()
    typed = {"discount": "7", "round_to": "down"}
    monkeypatch.setitem(PERMISSIONS, "bills.give_discount", {Role.OWNER})

    assert not typed.keys() & typed_on(client, booking).keys()
    question = asked(client, booking, transport="1503", **typed).text
    address = re.search(r'action="([^"]+/make/)"', question)[1]
    client.post(address, boxes_of(question, "make-bill") | typed)

    bill = till.the_bill(booking)
    assert (bill.discount, bill.round_off, till.total(bill)) == (0, 0, 17903)


def test_role_34_only_who_may_make_the_bill_is_asked_and_makes_it(
    client, signed_in, till, booking, monkeypatch
):
    signed_in()
    sent = boxes_of(asked(client, booking).text, "make-bill")
    monkeypatch.setitem(PERMISSIONS, "bills.make_final_bill", {Role.OWNER})

    assert 'value="make"' not in client.get(bill_page(booking)).text
    assert asked(client, booking).status_code == 403
    assert client.post(make_address(booking), sent).status_code == 403
    assert till.bills(booking) == []


def test_bill_8_when_something_moved_the_question_comes_back_with_the_new_total(
    client, signed_in, till, booking
):
    signed_in()
    question = asked(client, booking).text
    address = re.search(r'action="([^"]+/make/)"', question)[1]
    till.came_back(booking, "Chafing dish", whole=1)

    answer = client.post(address, boxes_of(question, "make-bill"), headers=IN_A_BOX)

    assert answer.status_code == 422
    said = words(answer.text)
    assert "so no bill was made. The total is ₹13,200 now." in said
    assert "Final bill ₹13,200" in said
    assert till.bills(booking) == []
    again = client.post(address, boxes_of(answer.text, "make-bill"), headers=IN_A_BOX)
    assert again.status_code == 204
    assert till.total(till.the_bill(booking)) == 13200


def test_bill_8_a_charge_saved_by_another_person_under_the_typed_one_is_named_and_asked_again(
    client, signed_in, till, booking
):
    """The total stays the same, so only the words say that 2,000 is about to be lost."""
    signed_in()
    question = asked(client, booking, transport="1500", washing="400").text
    assert "was saved meanwhile" not in question
    address = re.search(r'action="([^"]+/make/)"', question)[1]
    till.charge(booking, transport=2000)

    answer = client.post(address, boxes_of(question, "make-bill"), headers=IN_A_BOX)

    assert answer.status_code == 422
    said = words(answer.text)
    assert "Transport: ₹2,000 was saved meanwhile. This bill has ₹1,500 in its place." in said
    assert said.count("was saved meanwhile") == 1
    assert "Final bill ₹18,300" in said
    assert till.bills(booking) == []
    assert saved_charges(*till.place, booking) == {Charge.TRANSPORT: 2000}
    # Seen and said yes to, it is made.
    client.post(address, boxes_of(answer.text, "make-bill"), headers=IN_A_BOX)
    assert till.total(till.the_bill(booking)) == 18300
    assert saved_charges(*till.place, booking)[Charge.TRANSPORT] == 1500


def test_bill_8_the_first_question_names_it_too_when_it_was_saved_before_that(
    client, signed_in, till, booking
):
    signed_in()
    page = typed_on(client, booking, transport="1500", do="make")
    till.charge(booking, transport=2000)

    said = words(client.post(bill_page(booking), page, headers=IN_A_BOX).text)

    assert "Transport: ₹2,000 was saved meanwhile." in said


def test_with_no_script_close_takes_what_was_typed_back_to_the_page(
    client, signed_in, till, booking
):
    signed_in()
    question = asked(client, booking, {}, transport="1500", discount="5").text
    assert 'form="back-to-the-bill" aria-label="Close"' in question

    back = client.post(bill_page(booking), boxes_of(question, "back-to-the-bill"))

    boxes = boxes_of(back.text, "final-bill")
    assert (boxes["transport"], boxes["initial-transport"], boxes["discount"]) == ("1500", "", "5")
    assert saved_charges(*till.place, booking) == {}
    # Over the page the same Close only closes the box.
    over = asked(client, booking, transport="1500").text
    assert "data-box-close" in over
    assert "back-to-the-bill" not in over


def test_bill_9_an_amount_no_bill_can_hold_is_said_and_never_a_broken_page(client, signed_in, till):
    signed_in()
    gold = till.item(5000, name="Gold dish", rent=Decimal("9999999.99"))
    booking = till.back({gold: 5000})

    answer = asked(client, booking)

    assert answer.status_code == 422
    assert "The amount is too high for a bill: Gold dish. Check the price of one." in words(
        answer.text
    )
    client.post(make_address(booking), {**typed_on(client, booking), "seen": ""})
    assert till.bills(booking) == []


def test_an_old_question_after_another_person_made_the_bill_leads_to_it(
    client, signed_in, till, booking
):
    signed_in()
    question = asked(client, booking).text
    page = typed_on(client, booking, transport="1500")
    bill, _now = till.bill(booking)

    late = client.post(make_address(booking), boxes_of(question, "make-bill"))
    assert late.url == bill_page(booking)
    assert notices(late) == ["No bill was made. This is how it is now."]
    # And so does every button of an old page, but the sums still show.
    saved = client.post(bill_page(booking), page | {"do": "save"})
    assert notices(saved)[-1] == "Nothing was saved: it is Billed now. This is how it is."
    assert client.post(bill_page(booking), page | {"do": "look"}).status_code == 200
    assert till.bills(booking) == [bill]


def test_a_question_brought_back_after_its_bill_was_cancelled_makes_nothing(
    client, signed_in, till, booking
):
    signed_in()
    question = asked(client, booking).text
    address = re.search(r'action="([^"]+/make/)"', question)[1]
    client.post(address, boxes_of(question, "make-bill"))
    till.cancel_bill(till.the_bill(booking))

    answer = client.post(address, boxes_of(question, "make-bill"))

    assert notices(answer)[-1] == (
        "Nothing new was made: this form made the bill 26-27/0001, which was cancelled."
    )
    assert till.the_bill(booking) is None


# ---------------------------------------------------------------------------
# Once it is made


def test_bill_17_the_page_shows_the_balance_the_payments_and_the_paper(
    client, signed_in, till, booking
):
    signed_in()
    till.pay(booking, cash(6400), day=11)
    till.bill(booking)

    html = client.get(bill_page(booking)).text
    said = words(main_of(html))

    assert "Balance ₹10,000 Final bill ₹16,400 Paid 11 Dec, Cash −₹6,400" in said
    assert '<article class="paper"' in html
    assert "/add-payment/" in html
    assert reverse("bills:bill_file", args=[till.the_bill(booking).pk]) in html


def test_bill_21_the_page_says_what_there_is_to_give_back(client, signed_in, till, booking):
    signed_in()
    till.pay(booking, cash(17000))
    till.bill(booking)

    html = client.get(bill_page(booking)).text

    assert "Paid, and to give back ₹600 Final bill ₹16,400" in words(main_of(html))
    assert "/add-payment/" not in html


@pytest.mark.parametrize("headers", [{}, IN_A_BOX])
def test_bill_13_cancel_needs_a_reason_and_then_the_page_is_the_form_again(
    client, signed_in, till, booking, headers
):
    signed_in()
    bill, _now = till.bill(booking, discount=100, round_to=RoundTo.NONE)
    address = reverse("bills:cancel_final_bill", args=[bill.pk])
    assert (
        "It is kept with its number, and a new one takes the next number. The payments stay. "
        "The charged pieces are missing or broken again, and count in the stock."
    ) in words(client.get(address, headers=headers).text)

    refused = client.post(address, {"why": "", "note": ""}, headers=headers)
    assert refused.status_code == 422
    assert "Pick why it is cancelled." in refused.text
    answer = client.post(address, {"why": "count", "note": "Two more"}, headers=headers)

    assert (answer["HX-Redirect"] if headers else answer.url) == bill_page(booking)
    html = client.get(bill_page(booking)).text
    said = words(main_of(html))
    assert "Final bill 26-27/0001 was cancelled. The count was wrong. Two more" in said
    # The discount is there again, for the next one.
    assert boxes_of(html, "final-bill")["discount"] == "100"
    assert notices(client.post(address, {"why": "count", "note": ""}))[-1] == (
        "It was cancelled already."
    )


def test_the_form_opens_with_the_round_off_of_the_cancelled_bill(till, booking):
    for way in RoundTo:
        bill, _now = till.bill(booking, discount=7, round_to=way)
        bill, _now = till.cancel_bill(bill)

        assert BillForm(charges={}, before=bill).initial["round_to"] == way


def test_paper_15_a_cancelled_bill_has_a_page_of_its_own(client, signed_in, till, booking):
    signed_in()
    bill, _now = till.bill(booking)
    address = reverse("bills:cancelled_bill", args=[bill.pk])
    # One that counts has its booking's page.
    assert client.get(address).url == bill_page(booking)
    till.cancel_bill(bill, note="Wrong day")

    said = words(main_of(client.get(address).text))

    assert "Final bill 26-27/0001, cancelled" in said
    assert "A wrong charge or discount. Wrong day" in said
    assert address in client.get(bill_page(booking)).text


# ---------------------------------------------------------------------------
# On the booking's page


def test_the_next_step_of_a_booking_that_is_back_is_its_bill(client, signed_in, till, booking):
    signed_in()

    html = client.get(booking_page(booking)).text
    assert "Everything is counted. The final bill is next." in words(html)
    assert bill_page(booking) in html

    bill, _now = till.bill(booking)
    said = words(client.get(booking_page(booking)).text)
    assert "₹16,400 is still to pay. Add payment See the final bill" in said
    till.cancel_bill(bill)
    said = words(client.get(booking_page(booking)).text)
    assert "Final bill 26-27/0001 was cancelled. A wrong charge or discount." in said


def test_the_next_step_of_a_billed_booking_takes_the_payment_until_it_is_paid(
    client, signed_in, till, booking
):
    signed_in()
    till.bill(booking)

    def doors():
        html = main_of(client.get(booking_page(booking)).text)
        step = html[html.index('class="next-step"') :]
        step = step[: step.index("</div>\n</div>")]
        return re.findall(r'<a class="(btn[^"]*)" href="([^"]+)"', step)

    (pay, bill) = doors()
    assert pay[0] == "btn btn--primary"
    assert "/add-payment/" in pay[1]
    assert bill == ("btn", bill_page(booking))
    till.pay(booking, cash(16400))
    assert doors() == [("btn", bill_page(booking))]


def test_the_money_card_of_a_billed_booking_adds_up_to_its_balance(
    client, signed_in, till, booking
):
    signed_in()
    till.charge(booking, transport=1500, washing=400)
    till.bill(booking, discount=47, round_to=RoundTo.UP)
    till.pay(booking, cash(8260))

    said = words(main_of(client.get(booking_page(booking)).text))

    assert (
        "Rent ₹10,000 Extra charges ₹1,900 Missing and broken ₹6,400 Discount −₹47 Round-off ₹7 "
        "Final bill 26-27/0001 ₹18,260 Paid 12 Dec, Cash , correct it −₹8,260 Balance ₹10,000"
    ) in said
    assert "Balance due" in said


def test_a_paid_booking_takes_no_more_and_an_old_door_says_so(client, signed_in, till, booking):
    signed_in()
    till.bill(booking)
    till.pay(booking, cash(16400))

    html = client.get(booking_page(booking)).text
    assert "/add-payment/" not in html
    assert "Everything is paid." in words(html)
    address = reverse("bills:add_payment", args=[booking.pk, uuid.uuid7()])
    typed = {"amount": "5", "way": "cash", "reference": "", "more_amount": ""}
    typed |= {"more_reference": "", "paid_on": "2026-12-12", "opened_on": "2026-12-12"}
    answer = client.post(address, typed, headers=IN_A_BOX)
    assert (answer.status_code, till.balance(booking)) == (422, 0)
    assert "It is paid, so it takes no payment." in words(answer.text)


def test_bill_18_the_box_of_a_payment_offers_the_balance(client, signed_in, till, booking):
    signed_in()
    till.bill(booking)
    till.pay(booking, cash(6400))

    html = client.get(reverse("bills:add_payment", args=[booking.pk, uuid.uuid7()])).text

    assert 'data-fill-with="10000"' in html
    assert "The balance, ₹10,000" in words(html)


def test_role_18_the_office_reads_the_money_and_has_no_door_to_the_bill(
    client, signed_in, till, booking
):
    signed_in(Role.OFFICE_STAFF)
    till.bill(booking)

    html = main_of(client.get(booking_page(booking)).text)

    assert "Balance ₹16,400" in words(html)
    assert "final-bill" not in html


def test_role_18_and_29_the_godown_manager_reads_that_it_was_charged_and_no_amount(
    client, signed_in, till, booking
):
    signed_in(Role.GODOWN_MANAGER)
    till.pay(booking, cash(4321))
    till.bill(booking)

    html = without_random_digits(main_of(client.get(booking_page(booking)).text))

    assert "2 Chafing dish Did not come back. Charged on the final bill Found" in words(html)
    assert not re.search(r"4,?321|6,?400|16,?400|balance|paid|to pay|₹|&#8377;", html, re.I)


# ---------------------------------------------------------------------------
# Found


def found_address(till, booking, key=None):
    row = till.charged_row(booking, "Chafing dish")
    return reverse("godown:found", args=[row.pk, key or uuid.uuid7()])


@pytest.mark.parametrize("headers", [{}, IN_A_BOX])
def test_godown_21_a_found_piece_is_saved_and_can_be_undone(
    client, signed_in, till, booking, dish, headers
):
    signed_in(Role.GODOWN_MANAGER)
    till.bill(booking)
    address = found_address(till, booking)
    assert boxes_of(client.get(address).text, "found")["pieces"] == "1"

    answer = client.post(address, {"pieces": "2"}, headers=headers)

    assert (answer["HX-Redirect"] if headers else answer.url) == booking_page(booking)
    assert notices(answer) == ["Saved: 2 were found, and are in the stock again."]
    assert till.owned([dish]) == [100]
    # Sent twice it is one, and with another number it is an old page.
    assert notices(client.post(address, {"pieces": "2"}))[-1].startswith("Saved: 2 were found")
    assert notices(client.post(address, {"pieces": "1"}))[-1].startswith("Nothing new was saved")
    assert till.owned([dish]) == [100]

    html = client.get(booking_page(booking)).text
    assert "2 found after the final bill" in words(html)
    undo = re.search(r'href="(/godown/came-back/[^"]+/undo/)"', html)[1]
    assert "They leave the stock again then" in client.get(undo, headers=headers).text
    answer = client.post(undo, headers=headers)
    assert notices(answer)[-1] == "Undone. They are charged, and out of the stock again."
    assert till.owned([dish]) == [98]


def test_godown_21_an_undo_that_leaves_a_booking_short_says_so(client, signed_in, till, dish):
    signed_in(Role.GODOWN_MANAGER)
    booking = till.back({dish: 40}, {"Chafing dish": (38, 0)})
    till.bill(booking)
    step, _now = till.found(booking, "Chafing dish", 2)
    till.booked({dish: 100})

    answer = client.post(reverse("godown:undo_came_back", args=[step.pk]))

    assert notices(answer) == [
        "Undone. They are charged, and out of the stock again.",
        "Chafing dish is short now for another booking. Availability says on which day.",
    ]


def test_godown_21_the_box_is_gone_once_nothing_is_charged(client, signed_in, till, booking):
    signed_in(Role.GODOWN_MANAGER)
    bill, _now = till.bill(booking)
    address = found_address(till, booking)
    till.cancel_bill(bill)

    assert client.get(address).url == booking_page(booking)
    answer = client.post(address, {"pieces": "1"}, headers=IN_A_BOX)
    assert answer.status_code == 422
    assert "Mark them as come back." in answer.text
    assert till.saved(booking).status == Status.BACK


def test_role_9_the_boxes_of_the_form_are_the_charges_and_those_of_a_role_that_gives_a_discount():
    charges = {charge.value for charge in Charge}

    assert set(BillForm(charges={}).fields) == charges | {"discount", "round_to"}
    assert set(BillForm(charges={}, with_discount=False).fields) == charges
