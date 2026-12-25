"""New estimate and Edit (docs/rules/bookings.md, BOOK-3 to BOOK-19; docs/SCREENS.md).

The page is read and sent back as a browser with no script would: every button loads it again with
what was typed. What htmx gets in its place is tested at the end, and the scripts in tests/e2e. It
is Saturday 12 December 2026, 10 in the morning.
"""

import re
import threading
import uuid
from decimal import Decimal

import pytest
from django.contrib.messages import get_messages
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.bookings import selectors, services
from apps.bookings.models import Booking, Status, Venue
from apps.bookings.selectors import borrowed_of
from apps.bookings.tests.conftest import NOW, Office, at, on
from apps.bookings.tests.factories import VenueFactory, move_to
from apps.businesses.tests.factories import BranchFactory
from apps.core.tests.at_once import at_once
from apps.core.tests.page_reader import boxes_of, notices, words
from apps.customers.models import Customer
from apps.customers.tests.factories import CustomerFactory
from apps.stock.selectors import categories_of
from apps.stock.services import edit_item
from apps.stock.tests.factories import ItemFactory
from apps.users.models import Role
from apps.users.roles import PERMISSIONS

IN_A_PAGE = {"HX-Request": "true"}
MOVED = "The times moved with the event. Look at them, then save again."
LOADING_PASSED = (
    "The loading time has passed, so a new one is filled in. Look at the times, then save again."
)
MADE_BEFORE = "This page made number {} already, for {}."

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


class Form:
    """The form as a person has it open: they type in its boxes and press its buttons."""

    def __init__(self, client, address):
        self.client, self.address = client, address.partition("?")[0]
        self.read(client.get(address))

    def read(self, answer):
        self.answer = answer
        self.html = answer.text if answer.status_code in (200, 422) else ""
        if 'id="estimate"' in self.html:
            self.boxes = boxes_of(self.html, "estimate")
            del self.boxes["csrfmiddlewaretoken"]
        return self

    def type(self, **boxes):
        self.boxes |= boxes
        return self

    def send(self, asked="", **more):
        body = self.boxes | ({"do": asked} if asked else {})
        return self.client.post(self.address, body, **more)

    def press(self, asked):
        """A button that only changes the page."""
        assert f'name="do" value="{asked}"' in self.html or asked == "look", asked
        answer = self.send(asked)
        assert answer.status_code == 200
        return self.read(answer)

    def save(self, asked=""):
        return self.read(self.send(asked))

    def go_on(self):
        """The next send goes to the address that the form has now."""
        found = re.search(r'id="estimate" method="post" action="([^"]+)"', self.html)
        self.address = found[1]
        return self

    def add(self, item, pieces):
        self.type(item_q=item.name).press("look")
        return self.press(f"item:{item.pk}").type(**{f"line-{item.pk}-pieces": str(pieces)})

    def pieces(self, item):
        return self.boxes[f"line-{item.pk}-pieces"]

    @property
    def borrowed(self):
        """The keys of the borrowed items on the page."""
        return re.findall(r'name="borrowed-([0-9a-f-]{36})-pieces"', self.html)

    @property
    def said(self):
        return words(self.html[self.html.index("<main") :])

    @property
    def errors(self):
        return [words(one) for one in re.findall(r'class="field__error"[^>]*>(.*?)</p>', self.html)]

    @property
    def problems(self):
        """Why the form was refused as a whole, each red notice, also one with no words."""
        notice = r'notice--danger" role="alert">.*?<p class="notice__text">(.*?)</p>'
        return [words(one) for one in re.findall(notice, self.html)]

    @property
    def notices(self):
        """What the last answer said on the page it went on to."""
        return notices(self.answer)


@pytest.fixture
def new(client, signed_in):
    """Opens New estimate as Office Staff."""
    signed_in()

    def open_form(query=""):
        return Form(client, reverse("bookings:new_estimate", args=[uuid.uuid7()]) + query)

    return open_form


@pytest.fixture
def edit(client, signed_in):
    signed_in()

    def open_form(booking):
        return Form(client, reverse("bookings:edit", args=[booking.pk]))

    return open_form


@pytest.fixture
def dish(office):
    return office.item(10, name="Dish", rent=Decimal("180.00"))


@pytest.fixture
def filled(new, office, dish):
    """A form that is ready to save: a wedding on the 20th, with 4 dishes."""

    def fill(pieces=4, query=""):
        form = new(query or f"?customer={office.customer.pk}")
        form.type(event="Wedding", first_day="2026-12-20").press("look")
        return form.add(dish, pieces)

    return fill


def bookings_of(office):
    bookings = Booking.objects.for_business(office.business).for_branch(office.branch)
    return bookings.order_by("number")


# ---------------------------------------------------------------------------
# Who may do what


def test_role_20_22_and_24_the_owner_and_the_office_make_and_change_them():
    makers = {Role.OWNER, Role.OFFICE_STAFF}

    assert PERMISSIONS["bookings.save_estimate"] == makers
    assert PERMISSIONS["bookings.edit_booking"] == makers


@pytest.mark.parametrize(
    ("role", "status", "doors"),
    [
        (Role.OFFICE_STAFF, Status.ESTIMATE, {"Edit", "Copy"}),
        (Role.OWNER, Status.BOOKED, {"Edit", "Copy"}),
        # What can still change of these: test_edit_when_out.py.
        (Role.OFFICE_STAFF, Status.OUT, {"Edit", "Copy"}),
        (Role.OWNER, Status.BACK, {"Edit", "Copy"}),
        # Over: a copy makes a new one (BOOK-22).
        (Role.OFFICE_STAFF, Status.BILLED, {"Copy"}),
        (Role.OFFICE_STAFF, Status.CANCELLED, {"Copy"}),
        (Role.ACCOUNTANT, Status.ESTIMATE, set()),
        (Role.GODOWN_MANAGER, Status.BOOKED, set()),
        (Role.GODOWN_MANAGER, Status.OUT, set()),
        (Role.ACCOUNTANT, Status.BACK, set()),
    ],
)
def test_role_8_the_booking_page_has_the_doors_of_each_role(
    client, signed_in, office, dish, role, status, doors
):
    signed_in(role)
    booking = office.make({dish: 1}, booked=status != Status.ESTIMATE)
    if status == Status.CANCELLED:
        office.cancel(booking)
    elif status not in (Status.ESTIMATE, Status.BOOKED):
        move_to(booking, status, NOW)

    html = client.get(reverse("bookings:booking", args=[booking.pk])).text

    found = {"Edit"} if f"/bookings/{booking.pk}/edit/" in html else set()
    assert found | ({"Copy"} if f"?copy={booking.pk}" in html else set()) == doors


@pytest.mark.parametrize("role", [Role.OFFICE_STAFF, Role.ACCOUNTANT])
def test_role_8_new_estimate_stands_on_bookings_and_on_the_customers_page(
    client, signed_in, office, role
):
    signed_in(role)
    listed = client.get("/bookings/").text
    customer = client.get(reverse("bookings:customer", args=[office.customer.pk])).text

    may = role == Role.OFFICE_STAFF
    assert ("/bookings/new/" in listed) == may
    assert (f"?customer={office.customer.pk}" in customer) == may


def test_role_22_a_role_that_only_makes_estimates_changes_no_booking(
    client, edit, office, dish, monkeypatch
):
    booking = office.booked({dish: 1})
    form = edit(booking)
    monkeypatch.setitem(PERMISSIONS, "bookings.edit_booking", {Role.OWNER})

    assert form.send().status_code == 403
    assert client.get(form.address).url == reverse("bookings:booking", args=[booking.pk])


def test_role_21_a_role_that_may_not_book_makes_only_an_estimate(filled, office, monkeypatch):
    form = filled()
    monkeypatch.setitem(PERMISSIONS, "bookings.make_booking", {Role.OWNER})

    assert form.send("book").status_code == 403
    assert not bookings_of(office).exists()


def test_role_19_a_role_that_may_not_add_a_customer_adds_none_here(
    new, edit, office, dish, monkeypatch
):
    form = new("?day=2026-12-20").type(event="Wedding", customer_q="Lotus").press("look")
    form.press("new_customer").add(dish, 1)
    monkeypatch.setitem(PERMISSIONS, "customers.save_customer", {Role.OWNER})

    # Neither with its own button nor along with the estimate.
    assert form.send("save_customer").status_code == 403
    assert form.send().status_code == 403
    assert not Customer.objects.for_business(office.business).filter(name="Lotus").exists()
    assert not bookings_of(office).exists()
    # They still pick one who is there.
    for page in (new(), edit(office.make({dish: 1})).press("change_customer")):
        assert "Find a customer" in page.said
        assert "Add a customer" not in page.said
        assert page.send("new_customer").status_code == 403


# ---------------------------------------------------------------------------
# A new estimate


def test_book_3_an_estimate_is_made_from_the_first_call(new, office, dish):
    pearl = CustomerFactory(business=office.business, name="Pearl Events", place="Hill Town")
    form = new()

    form.type(customer_q="pearl").press("look")
    assert "Pearl Events Hill Town" in form.said
    form.press(f"customer:{pearl.pk}").press("event:Nikah")
    form.type(first_day="2026-12-20", venue_q=office.venue.name).press("look")
    form.press(f"venue:{office.venue.pk}").add(dish, 4)
    form.type(
        site_manager=" Ravi ",
        service_staff="8",
        contact_name="Meera",
        contact_phone="90000 00001",
        note="Gate at the back",
        for_godown="Bring the long table",
    )
    form.save()

    (made,) = bookings_of(office)
    assert form.answer.url == reverse("bookings:booking", args=[made.pk])
    assert form.notices == [f"Saved. It is estimate {made.number}, not booked yet."]
    assert (made.status, made.customer, made.event) == (Status.ESTIMATE, pearl, "Nikah")
    assert (made.first_day, made.last_day, made.venue) == (on(20), on(20), office.venue)
    assert (made.loading_at, made.setup_at, made.back_at) == (at(19, 14), at(19, 16), at(21, 11))
    assert office.lines(made) == {"Dish": 4}
    # BOOK-19
    assert (made.site_manager, made.service_staff) == ("Ravi", 8)
    assert (made.contact_name, made.contact_phone) == ("Meera", "+919000000001")
    assert (made.note, made.for_godown) == ("Gate at the back", "Bring the long table")


def test_book_3_what_is_missing_is_said_beside_its_box(new, office):
    form = new().save()

    assert form.answer.status_code == 422
    assert form.errors == [
        "Pick the customer, or add a new one.",
        "Type what the event is.",
        # The times come from it, so nothing is said about them.
        "Pick a day.",
        "Add at least one item.",
    ]
    # The first of them takes the keyboard.
    first = form.html.index("autofocus")
    assert "customer_q" in form.html[form.html.rindex("<input", 0, first) : first]
    assert not bookings_of(office).exists()


@pytest.mark.parametrize(
    ("day", "said"),
    [
        ("2026-12-11", "This day has passed."),
        ("2028-12-12", "This is more than two years ahead."),
        ("0026-12-20", "Look at the year."),
        ("9999-12-31", "Look at the year."),
        ("0001-01-01", "Look at the year."),
        ("tomorrow", "Pick a day."),
    ],
)
def test_book_3_a_date_that_cannot_be_is_refused(filled, office, day, said):
    form = filled().type(first_day=day).press("look").save()

    assert said in form.errors
    assert form.boxes["first_day"] == day
    assert not bookings_of(office).exists()


@pytest.mark.parametrize(
    ("day", "said"),
    [("2026-12-01", "This day has passed."), ("2029-01-01", "This is more than two years ahead.")],
)
def test_book_3_a_wrong_date_is_said_together_with_what_is_missing(new, day, said):
    form = new().type(first_day=day).save()

    assert form.errors == [
        "Pick the customer, or add a new one.",
        "Type what the event is.",
        said,
        "Add at least one item.",
    ]


def test_book_3_a_saved_one_is_never_moved_to_a_day_that_has_passed(edit, office, dish):
    """A slip in the month would hide an estimate that is still open."""
    booking = office.make({dish: 1})

    form = edit(booking).type(first_day="2026-12-11").press("look").save()

    assert form.errors == ["This day has passed."]
    assert office.saved(booking).first_day == on(20)


def test_book_3_the_venue_can_wait(filled, office):
    filled().save()

    assert bookings_of(office).get().venue is None


def test_a_refused_form_keeps_everything_that_was_typed(filled, office, dish):
    form = filled().press("new_borrowed")
    (key,) = form.borrowed
    form.type(
        event="",
        note="Two gates",
        service_staff="many",
        **{f"borrowed-{key}-name": "Arch", f"borrowed-{key}-lender": "Sample Group"},
    )
    sent = dict(form.boxes)

    form.save()

    assert form.answer.status_code == 422
    assert form.boxes == sent
    assert form.errors == [
        "Type what the event is.",
        "Type how many as a whole number, like 8.",
        "Type an amount.",
    ]


def test_a_day_or_a_customer_in_the_address_opens_the_form_with_it(new, office):
    form = new("?day=2026-12-24")
    assert form.boxes["first_day"] == "2026-12-24"
    assert form.boxes["loading_at"] == "2026-12-23T14:00"

    assert new(f"?customer={office.customer.pk}").boxes["customer"] == str(office.customer.pk)
    theirs = CustomerFactory()
    for query in (
        "?day=2026-12-11",
        "?day=2029-01-01",
        "?day=2026-02-31",
        "?day=x",
        "?customer=x",
        f"?customer={theirs.pk}",
        "?copy=x",
    ):
        form = new(query)
        assert form.boxes["first_day"] == ""
        assert "customer" not in form.boxes


def test_the_total_counts_the_lines_and_the_borrowed_items(filled):
    form = filled(4).press("new_borrowed")
    (key,) = form.borrowed
    form.type(**{f"borrowed-{key}-pieces": "2", f"borrowed-{key}-rent": "100.50"}).press("look")

    assert "₹921 6 pieces" in form.said


# ---------------------------------------------------------------------------
# The times


def test_book_4_the_times_move_with_the_event_and_show_before_the_save(filled, office):
    form = filled().type(first_day="2026-12-25")

    # With no script nothing moved them yet, so the save comes back with them.
    form.save()
    assert MOVED in form.said
    assert "Loading Thu 24 Dec, 2:00 PM. Back Sat 26 Dec, 11:00 AM." in form.said
    assert '<details class="fold" open>' in form.html
    assert not bookings_of(office).exists()

    form.save()
    made = bookings_of(office).get()
    assert (made.first_day, made.last_day) == (on(25), on(25))
    assert (made.loading_at, made.back_at) == (at(24, 14), at(26, 11))


def test_book_4_a_time_that_was_set_by_hand_moves_with_the_event_and_the_rest_is_usual(filled):
    form = filled().type(loading_at="2026-12-18T09:30").press("look")
    assert form.boxes["setup_at"] == "2026-12-19T16:00"

    form.type(first_day="2026-12-25").press("look")
    # Also at the second move, when it is not what was typed just now.
    form.type(first_day="2026-12-28").press("look")

    assert form.boxes["loading_at"] == "2026-12-26T09:30"
    assert form.boxes["setup_at"] == "2026-12-27T16:00"
    assert form.boxes["back_at"] == "2026-12-29T11:00"
    assert form.boxes["last_day"] == "2026-12-28"


def test_book_4_and_6_the_time_back_moves_with_the_last_day(filled, office):
    form = filled().type(last_day="2026-12-22").press("look")
    assert form.boxes["back_at"] == "2026-12-23T11:00"
    assert form.boxes["loading_at"] == "2026-12-19T14:00"

    form.type(first_day="2026-12-21").press("look")
    assert (form.boxes["last_day"], form.boxes["back_at"]) == ("2026-12-23", "2026-12-24T11:00")
    form.save()
    assert bookings_of(office).get().last_day == on(23)


def test_book_4_a_time_back_that_was_set_by_hand_moves_with_the_last_day(filled, office):
    form = filled().type(back_at="2026-12-21T18:00").press("look")

    form.type(last_day="2026-12-22").press("look")
    assert form.boxes["back_at"] == "2026-12-23T18:00"
    # The rest stands before the event, so it stays.
    assert form.boxes["loading_at"] == "2026-12-19T14:00"

    form.save()
    assert bookings_of(office).get().back_at == at(23, 18)


@pytest.mark.parametrize(
    ("picked", "back_at"), [("2026-12-22", at(25, 18)), ("2026-12-23", at(26, 18))]
)
def test_book_4_an_emptied_last_day_keeps_the_time_back_that_was_set_by_hand(
    filled, office, picked, back_at
):
    form = filled().type(last_day="2026-12-22").press("look")
    form.type(back_at="2026-12-25T18:00").press("look")

    form.type(last_day="").press("look")
    assert (form.boxes["last_day"], form.boxes["back_at"]) == ("", "2026-12-25T18:00")

    form.type(last_day=picked).press("look").save()
    assert bookings_of(office).get().back_at == back_at


def test_book_4_an_emptied_last_day_still_moves_with_the_event(filled):
    form = filled().type(last_day="2026-12-22").press("look").type(last_day="").press("look")

    form.type(first_day="2026-12-24").press("look")

    assert (form.boxes["last_day"], form.boxes["back_at"]) == ("2026-12-26", "2026-12-27T11:00")


def test_book_4_a_time_that_is_emptied_is_asked_for_and_never_filled_in_again(filled):
    form = filled().type(back_at="").press("look")
    assert form.boxes["back_at"] == ""

    assert form.save().errors == ["Pick the day and the time."]


def test_book_24_for_an_event_tonight_the_soonest_times_stand_open(new, office, dish, monkeypatch):
    form = new("?day=2026-12-12")
    assert '<details class="fold" open>' in form.html
    assert form.boxes["loading_at"] == "2026-12-12T11:00"
    assert form.boxes["setup_at"] == "2026-12-12T13:00"

    # The hour passed while the form was open: it says so, and never saves a time that has passed.
    form.type(customer_q=office.customer.name).press("look")
    form.press(f"customer:{office.customer.pk}").type(event="Wedding").add(dish, 1)
    monkeypatch.setattr(timezone, "now", lambda: at(12, 11, 5))
    form.save()
    # The event did not move.
    assert LOADING_PASSED in form.said
    assert MOVED not in form.said
    assert form.boxes["loading_at"] == "2026-12-12T12:00"
    form.save()
    assert bookings_of(office).get().loading_at == at(12, 12)


def test_book_24_moved_to_another_week_the_times_are_the_usual_ones_again(new):
    form = new("?day=2026-12-12").type(first_day="2026-12-20").press("look")

    assert form.boxes["loading_at"] == "2026-12-19T14:00"
    assert form.boxes["setup_at"] == "2026-12-19T16:00"


def test_book_5_times_that_are_not_in_order_are_refused_beside_their_box(filled):
    form = filled().type(setup_at="2026-12-19T13:00").press("look").save()

    assert form.errors == ["The setup must be after the loading."]
    assert '<details class="fold" open>' in form.html


# ---------------------------------------------------------------------------
# What is free


def test_book_8_each_item_says_how_many_are_free_over_this_trip(new, office, dish):
    office.booked({dish: 7}, day=20)
    form = new("?day=2026-12-20")

    form.type(item_q="dish").press("look")
    assert "Dish 3 available, ₹180 a piece" in form.said
    form.press(f"item:{dish.pk}").type(**{f"line-{dish.pk}-pieces": "4"}).press("look")
    assert "Dish 3 available, ₹720" in form.said
    assert "1 short. Only 3 are free for this trip. You own 10. Held by" in form.said
    assert "1 item short" in form.said

    # As soon as the times change.
    form.type(first_day="2026-12-25").press("look")
    assert "10 available" in form.said
    assert "short" not in form.said


def test_book_8_with_no_date_yet_nothing_is_said_to_be_free(new, dish):
    form = new().type(item_q="dish").press("look").press(f"item:{dish.pk}")

    assert "available" not in form.said
    assert form.pieces(dish) == "1"


def test_book_8_what_the_page_shows_free_is_what_the_save_takes(filled, office, dish):
    """To the last piece, with another load that is there only in the middle of the trip."""
    office.trip({dish: 6}, at(20, 9), at(20, 12))

    form = filled(5).press("look")
    assert "Dish 4 available" in form.said
    form.type(venue_q=office.venue.name).press("look").press(f"venue:{office.venue.pk}")
    # The button is closed, and the server refuses it by itself.
    assert re.search(r'id="book-now"[^>]*disabled', form.html)
    form.save("book")
    assert form.answer.status_code == 422
    assert "Not saved: some pieces are short." in form.said
    assert "Dish: 1 short. You own 10. Held by" in form.said

    form.type(**{f"line-{dish.pk}-pieces": "4"}).save("book")
    assert form.answer.status_code == 302


def test_avail_12_on_edit_the_booking_never_competes_with_itself(edit, office, dish):
    booking = office.booked({dish: 8})

    form = edit(booking)

    assert "Dish 10 available, ₹1,440" in form.said


def test_avail_13_who_holds_the_pieces_is_named_a_late_load_first(filled, office, dish):
    booked = office.booked({dish: 3}, day=20)
    late = office.out({dish: 6}, at(9, 9), at(10, 11))

    form = filled(4)
    form.press("look")

    beside = ", opens in a new tab"
    late_one = f"{late.customer.name}, booking {late.number} 6 Out, 2 days late {beside}"
    other = f"{booked.customer.name}, booking {booked.number} 3 booked {beside}"
    said = f"3 short. Only 1 is free for this trip. You own 10. Held by {late_one} {other}"
    assert said in form.said
    # It opens beside the form, so nothing typed is lost.
    assert f'href="{reverse("bookings:booking", args=[late.pk])}" target="_blank"' in form.html


def test_avail_13_more_than_there_are_says_how_many_you_own(filled):
    assert "2 short. Only 10 are free for this trip. You own 10." in filled(12).press("look").said


def test_avail_14_a_short_booking_can_still_be_changed_when_it_asks_for_no_more(edit, office, dish):
    booking = office.booked({dish: 8})
    office.out({dish: 5}, at(9, 9), at(10, 11))

    form = edit(booking)
    assert "3 short." in form.said
    form.type(site_manager="Ravi", **{f"line-{dish.pk}-pieces": "7"}).save()
    assert form.answer.status_code == 302

    form = edit(booking).type(**{f"line-{dish.pk}-pieces": "9"}).save()
    assert form.answer.status_code == 422
    assert "Not saved: some pieces are short." in form.said
    assert form.pieces(dish) == "9"
    assert office.lines(booking) == {"Dish": 7}


def test_book_9_an_estimate_is_saved_while_an_item_is_short(filled, office):
    form = filled(12).save()

    assert form.answer.status_code == 302
    assert office.short(bookings_of(office).get()) == {"Dish": 2}


# ---------------------------------------------------------------------------
# Book now


def test_book_13_a_yes_on_the_first_call_is_a_booking_at_once(filled, office):
    form = filled().type(venue_q=office.venue.name).press("look").press(f"venue:{office.venue.pk}")
    form.save("book")

    made = bookings_of(office).get()
    assert made.status == Status.BOOKED
    assert form.notices == ["It is booked. Its pieces are held from Sat 19 Dec, 2:00 PM."]


def test_book_13_with_no_venue_it_is_not_booked(filled, office):
    form = filled().save("book")

    assert form.errors == ["A booking needs its venue."]
    assert not bookings_of(office).exists()


# ---------------------------------------------------------------------------
# The same form sent twice


@pytest.mark.parametrize("asked", ["", "book"])
def test_book_14_the_same_form_sent_twice_makes_one_and_says_the_same(filled, office, asked):
    form = filled().type(venue_q=office.venue.name).press("look").press(f"venue:{office.venue.pk}")
    form = form.press("new_borrowed")
    (key,) = form.borrowed
    form.type(**{f"borrowed-{key}-name": " Arch ", f"borrowed-{key}-lender": "Sample Group"})
    form.type(**{f"borrowed-{key}-rent": "100"}, note="Two\ngates", for_godown="Ladder 1\nBoards 3")

    first, second = form.save(asked).notices[-1], form.save(asked).notices[-1]

    assert first == second
    assert first.startswith(("Saved.", "It is booked."))
    assert bookings_of(office).count() == 1


def test_book_14_with_a_new_customer_and_a_new_venue_it_still_makes_one_of_each(new, office, dish):
    form = new("?day=2026-12-20").type(event="Wedding").press("new_customer").add(dish, 1)
    form.type(venue_q="Lake Hall").press("look").press("new_venue")
    form.type(**{"new_customer-name": "Lotus", "new_venue-town": "Lake Town"})

    form.save()
    assert form.answer.status_code == 302
    assert form.save().notices[-1].startswith("Saved.")

    made = bookings_of(office).get()
    assert (made.customer.name, str(made.venue)) == ("Lotus", "Lake Hall, Lake Town")


def test_book_14_an_old_page_brought_back_with_back_saves_nothing_new(filled, office, dish):
    form = filled()
    form.save()
    made = bookings_of(office).get()

    changed = form.boxes | {"event": "Reception"}
    answer = form.client.post(form.address, changed)
    assert answer.status_code == 422
    assert MADE_BEFORE.format(made.number, made.customer.name) in words(answer.text)
    # Nor does Book now book the estimate that the same page made.
    form.save("book")
    assert form.notices[-1].startswith(
        f"Nothing new was saved: this form already made number {made.number}."
    )
    assert form.answer.url == reverse("bookings:booking", args=[made.pk])
    assert (bookings_of(office).get().event, bookings_of(office).get().status) == (
        "Wedding",
        Status.ESTIMATE,
    )
    # Opened again by its address, it is what it made.
    assert form.client.get(form.address).url == reverse("bookings:booking", args=[made.pk])


def test_book_14_an_old_page_adds_no_customer_and_no_venue_either(filled, office):
    form = filled()
    form.save()

    form.press("look").press("change_customer").press("new_customer")
    form.type(venue_q="Lake Hall").press("look").press("new_venue")
    form.type(**{"new_customer-name": "Lotus", "new_venue-town": "Lake Town"}).save()

    # Both still stand typed, in their open boxes.
    assert form.answer.status_code == 422
    assert (form.boxes["new_customer-name"], form.boxes["new_venue-town"]) == ("Lotus", "Lake Town")
    assert not Customer.objects.for_business(office.business).filter(name="Lotus").exists()
    assert not Venue.objects.for_business(office.business).filter(name="Lake Hall").exists()


@pytest.mark.parametrize("asked", ["", "book"])
def test_book_14_two_tabs_of_one_page_make_two_estimates_and_lose_nothing(
    client, new, office, dish, asked
):
    """Two tabs opened from one link share one key. The second one comes back with everything that
    is typed in it, under a key of its own."""
    pearl = CustomerFactory(business=office.business, name="Pearl Events")
    first = new()
    second = Form(client, first.address)
    for tab, customer, day in ((first, office.customer, 20), (second, pearl, 27)):
        tab.type(customer_q=customer.name).press("look").press(f"customer:{customer.pk}")
        tab.type(event="Wedding", first_day=f"2026-12-{day}", venue_q=office.venue.name)
        tab.press("look").press(f"venue:{office.venue.pk}").add(dish, 4)
    (key,) = second.press("new_borrowed").borrowed
    second.type(**{f"borrowed-{key}-name": "Arch", f"borrowed-{key}-lender": "Sample Group"})
    second.type(**{f"borrowed-{key}-rent": "100", "note": "Two gates"})
    first.save()
    (made,) = bookings_of(office)

    second.save(asked)
    assert second.answer.status_code == 422
    assert MADE_BEFORE.format(made.number, office.customer.name) in second.said
    assert f'href="{reverse("bookings:booking", args=[made.pk])}"' in second.html
    assert bookings_of(office).count() == 1

    # The same form once more, at the address that it has now.
    second.go_on()
    assert second.address != first.address
    second.save(asked)
    assert second.answer.status_code == 302
    made, other = bookings_of(office)
    assert (made.customer, made.first_day) == (office.customer, on(20))
    assert (other.customer, other.first_day, other.note) == (pearl, on(27), "Two gates")
    assert other.status == (Status.BOOKED if asked else Status.ESTIMATE)
    assert office.lines(other) == {"Dish": 4}
    assert [one.name for one in borrowed_of(*office.place, other)] == ["Arch"]


def test_book_14_what_was_borrowed_on_the_first_one_is_borrowed_again_on_the_next(filled, office):
    """An old page brought back by Back has the keys of what it saved."""
    form = filled().press("new_borrowed")
    (key,) = form.borrowed
    form.type(**{f"borrowed-{key}-name": "Arch", f"borrowed-{key}-lender": "Sample Group"})
    form.type(**{f"borrowed-{key}-rent": "100"}).save()

    form.type(event="Reception").save()
    form.go_on()
    form.save()

    assert form.answer.status_code == 302
    for booking in bookings_of(office):
        assert [one.name for one in borrowed_of(*office.place, booking)] == ["Arch"]


def test_book_14_a_new_name_on_an_old_page_is_another_customer_and_another_venue(new, office, dish):
    """Their keys were used as well, so without a look the ones of the first save would be taken."""
    form = new("?day=2026-12-20").type(event="Wedding").press("new_customer").add(dish, 1)
    form.type(venue_q="Lake Hall").press("look").press("new_venue")
    form.type(**{"new_customer-name": "Lotus", "new_venue-town": "Lake Town"}).save()

    form.type(**{"new_customer-name": "Rose", "new_venue-name": "Hill Hall"}).save()
    assert MADE_BEFORE.format(1001, "Lotus") in form.said
    form.go_on()
    form.save()

    said = [(one.customer.name, one.venue.name) for one in bookings_of(office)]
    assert said == [("Lotus", "Lake Hall"), ("Rose", "Hill Hall")]


def test_book_14_a_new_name_on_an_old_page_keeps_the_home_that_is_typed_with_it(new, office, dish):
    """A home is saved under its customer, so the key of the first one's home is not found under
    the other one."""
    form = new("?day=2026-12-20").type(event="Wedding").press("new_customer").add(dish, 1)
    form.type(venue_q="Rose House").press("look").press("new_venue")
    form.type(**{"new_venue-town": "Hill Town", "new_venue-is_home": "on"})
    form.type(**{"new_customer-name": "Lotus"}).save()

    form.type(**{"new_customer-name": "Rose"}).save()
    assert form.answer.status_code == 422
    assert MADE_BEFORE.format(1001, "Lotus") in form.said
    assert (form.boxes["new_customer-name"], form.boxes["new_venue-town"]) == ("Rose", "Hill Town")

    # The second save, and the same once more because its answer was lost.
    form.go_on()
    for _send in range(2):
        form.save()
        assert form.answer.status_code == 302
        said = [(one.customer.name, one.venue.customer.name) for one in bookings_of(office)]
        assert said == [("Lotus", "Lotus"), ("Rose", "Rose")]


def test_book_14_a_venue_that_becomes_a_home_on_an_old_page_is_another_venue(filled, office):
    form = filled().type(venue_q="Rose House").press("look").press("new_venue")
    form.type(**{"new_venue-town": "Hill Town"}).save()

    form.type(**{"new_venue-is_home": "on", "event": "Reception"}).save()
    assert MADE_BEFORE.format(1001, office.customer.name) in form.said
    assert form.boxes["new_venue-is_home"] == "on"


def test_book_14_a_home_whose_answer_was_lost_is_no_home_of_the_next_customer(filled, office):
    """The home was saved, but the page does not know it, and somebody else is picked."""
    form = filled().type(venue_q="Rose House").press("look").press("new_venue")
    form.type(**{"new_venue-town": "Hill Town", "new_venue-is_home": "on"}).send("save_venue")
    other = CustomerFactory(business=office.business, name="Zebra Events")
    form.press("change_customer").type(customer_q="zebra").press("look")
    form.press(f"customer:{other.pk}").press("save_venue")

    homes = Venue.objects.for_business(office.business).filter(name="Rose House")
    assert {home.customer for home in homes} == {office.customer, other}


@pytest.mark.parametrize(
    ("sent", "again"),
    [
        pytest.param(at(12, 10, 59), at(12, 11, 1), id="the filled-in loading time passed"),
        pytest.param(at(12, 23, 50), at(13, 0, 5), id="the day of the event passed"),
    ],
)
def test_book_14_a_form_sent_again_after_its_times_have_passed_still_makes_one(
    new, office, dish, monkeypatch, sent, again
):
    monkeypatch.setattr(timezone, "now", lambda: sent)
    form = new(f"?day=2026-12-12&customer={office.customer.pk}").type(event="Wedding")
    form.add(dish, 1)
    # Nobody saw this answer.
    assert form.send().status_code == 302

    monkeypatch.setattr(timezone, "now", lambda: again)
    form.save()

    assert form.answer.status_code == 302
    assert form.notices == ["Saved. It is estimate 1001, not booked yet."]
    assert bookings_of(office).count() == 1


def test_a_page_in_place_gets_the_new_address_with_the_form(filled):
    form = filled()
    form.save()

    answer = form.type(event="Reception").send(headers=IN_A_PAGE)

    assert answer.status_code == 422
    assert "<html" not in answer.text
    assert f'action="{answer["HX-Replace-Url"]}"' in answer.text


@pytest.mark.parametrize("asked", ["", "book"])
def test_after_a_lost_answer_each_thing_is_said_once(filled, office, asked):
    form = filled().type(venue_q=office.venue.name).press("look").press(f"venue:{office.venue.pk}")
    # Nobody saw the first answer.
    form.send(asked)
    page = form.client.get(form.send(asked).url).text
    assert words(page).count("It is booked." if asked else "Saved. It is estimate") == 1

    # Nor does it stand beside what is said about something else that was typed.
    form.send(asked)
    form.type(event="Reception").save(asked)
    assert MADE_BEFORE.format(1001, office.customer.name) in form.said
    for page in (form.html, form.client.get("/bookings/").text):
        assert not re.search("Saved[.]|It is booked", words(page))


def test_a_booking_that_was_made_with_a_lost_answer_says_so_once(client, signed_in, office, dish):
    signed_in()
    address = reverse("bookings:book", args=[office.make({dish: 1}).pk])
    client.post(address)

    page = client.post(address, follow=True)

    assert words(page.text).count("It is booked.") == 1


@pytest.mark.django_db(transaction=True)
def test_book_14_two_sends_that_meet_say_what_was_really_saved(filled, office, monkeypatch):
    """Save estimate and Book now of one form, both past the first look at its key."""
    form = filled().type(venue_q=office.venue.name).press("look").press(f"venue:{office.venue.pk}")
    both_looked = threading.Barrier(2, timeout=20)
    look = selectors.saved_booking

    def look_together(*asked):
        saved = look(*asked)
        both_looked.wait()
        return saved

    monkeypatch.setattr(selectors, "saved_booking", look_together)

    def send(asked):
        client = Client()
        client.cookies = form.client.cookies.copy()
        return client.post(form.address, form.boxes | {"do": asked})

    answers = at_once(lambda: send(""), lambda: send("book"))

    made = bookings_of(office).get()
    said = [str(message) for answer in answers for message in get_messages(answer.wsgi_request)]
    first, other = said if made.status == Status.ESTIMATE else reversed(said)
    assert first.startswith("It is booked." if made.status == Status.BOOKED else "Saved.")
    assert other.startswith("Nothing new was saved")


def test_an_ask_that_comes_after_the_save_only_shows(filled, office):
    form = filled()
    form.save()

    assert form.send("look").status_code == 200
    assert bookings_of(office).count() == 1


# ---------------------------------------------------------------------------
# The customer


def test_cust_3_and_4_a_customer_is_found_by_name_place_or_number(new, office):
    first = CustomerFactory(business=office.business, name="Lotus", place="Hill Town")
    second = CustomerFactory(
        business=office.business, name="Lotus", place="Lake Town", phone="+919000000021"
    )
    CustomerFactory(name="Lotus")

    form = new().type(customer_q="lotus").press("look")
    assert re.findall(r'value="customer:([^"]*)"', form.html) == [str(first.pk), str(second.pk)]
    assert "Lotus Lake Town, 90000 00021" in form.said
    form.type(customer_q="90000 00021").press("look")
    assert re.findall(r'value="customer:([^"]*)"', form.html) == [str(second.pk)]


def test_only_the_first_few_show_with_how_many_more(new, office):
    for n in range(8):
        CustomerFactory(business=office.business, name=f"Lotus {n}")

    form = new().type(customer_q="lotus").press("look")

    assert form.html.count('value="customer:') == 6
    assert "2 more match. Type more of the name." in form.said


def test_cust_5_a_customer_is_added_in_the_middle_and_nothing_typed_is_lost(new, office, dish):
    form = new("?day=2026-12-20").add(dish, 4).type(event="Wedding", note="Two gates")
    before = {name: form.boxes[name] for name in ("event", "note", "first_day", "loading_at")}

    form.type(customer_q="Lotus Events").press("new_customer")
    assert form.boxes["new_customer-name"] == "Lotus Events"
    form.type(**{"new_customer-phone": "90000 00031", "new_customer-place": "Hill Town"})
    form.press("save_customer")

    lotus = Customer.objects.for_business(office.business).get(name="Lotus Events")
    assert lotus.phone == "+919000000031"
    assert form.boxes["customer"] == str(lotus.pk)
    assert "Lotus Events Event company, Hill Town Change" in form.said
    assert {name: form.boxes[name] for name in before} == before
    assert form.pieces(dish) == "4"
    form.save()
    assert bookings_of(office).get().customer == lotus


def test_cust_5_a_typed_number_opens_the_new_customer_with_it(new):
    form = new().type(customer_q="90000 00031").press("new_customer")

    assert (form.boxes["new_customer-name"], form.boxes["new_customer-phone"]) == (
        "",
        "90000 00031",
    )
    form.press("no_new_customer")
    assert form.boxes["customer_q"] == "90000 00031"


def test_a_second_tap_on_a_part_that_opens_or_closes_keeps_what_was_typed(new):
    """On a phone the second tap goes after the first answer, with the page as it is by then."""
    form = new().type(customer_q="Lotus", venue_q="Lake Hall").press("look")

    for _tap in range(2):
        form.read(form.send("new_customer"))
        form.read(form.send("new_venue"))
    assert form.boxes["new_customer-name"] == "Lotus"
    assert form.boxes["new_venue-name"] == "Lake Hall"

    for _tap in range(2):
        form.read(form.send("no_new_customer"))
        form.read(form.send("no_new_venue"))
    assert (form.boxes["customer_q"], form.boxes["venue_q"]) == ("Lotus", "Lake Hall")


def test_cust_5_an_added_customer_stays_when_the_estimate_is_refused(new, office, dish):
    form = new("?day=2026-12-20").press("new_customer").add(dish, 1)
    form.type(**{"new_customer-name": "Lotus"}).save()

    # Saved with the same tap, and the event's name is still missing.
    assert form.errors == ["Type what the event is."]
    lotus = Customer.objects.for_business(office.business).get(name="Lotus")
    assert form.boxes["customer"] == str(lotus.pk)
    form.type(event="Wedding").save()
    assert bookings_of(office).get().customer == lotus
    assert Customer.objects.for_business(office.business).filter(name="Lotus").count() == 1


def test_cust_2_a_taken_number_names_who_has_it_with_a_way_to_pick_them(new, office):
    pearl = CustomerFactory(
        business=office.business, name="Pearl", place="Hill Town", phone="+919000000011"
    )
    form = new().press("new_customer")
    form.type(**{"new_customer-name": "Perl", "new_customer-phone": "9000000011"})

    form.press("save_customer")

    assert form.errors == ["Pearl, Hill Town has this number already."]
    assert form.boxes["new_customer-name"] == "Perl"
    form.press(f"customer:{pearl.pk}")
    assert form.boxes["customer"] == str(pearl.pk)
    assert "new_customer-name" not in form.boxes


def test_change_goes_back_to_the_search_with_the_one_who_was_picked_first(new, office):
    form = new(f"?customer={office.customer.pk}").press("change_customer")

    assert form.boxes["customer_q"] == office.customer.name
    assert f'value="customer:{office.customer.pk}"' in form.html
    # Nobody is picked now, so nothing is saved for the one before.
    assert "Pick the customer, or add a new one." in form.save().errors


def test_cust_8_a_customer_that_was_put_together_meanwhile_is_asked_for_again(filled, office):
    from apps.bookings.services import put_together

    form = filled()
    right = CustomerFactory(business=office.business)
    put_together(office.business, office.customer.pk, right.pk, office.person)

    assert form.save().errors == ["Pick the customer again."]


# ---------------------------------------------------------------------------
# The venue


def test_venue_1_a_venue_is_picked_or_added_with_its_name_and_town(filled, office):
    form = filled().type(venue_q="Lake Hall").press("look")
    assert "No venue matches." in form.said
    # What was typed is never dropped in silence.
    assert form.save().errors == ["Pick the venue from the list, or add it."]

    form.press("new_venue")
    assert form.boxes["new_venue-name"] == "Lake Hall"
    assert form.press("save_venue").errors == ["Type the town."]
    form.type(**{"new_venue-town": "Lake Town"}).press("save_venue")

    venue = Venue.objects.for_business(office.business).get(name="Lake Hall")
    assert (venue.town, venue.customer) == ("Lake Town", None)
    assert form.boxes["venue_q"] == "Lake Hall, Lake Town"
    form.save()
    assert bookings_of(office).get().venue == venue


def test_venue_1_one_that_is_saved_already_is_offered(new, office):
    form = new().type(venue_q="x").press("look").press("new_venue")
    form.type(
        **{"new_venue-name": office.venue.name.upper(), "new_venue-town": office.venue.town}
    ).press("save_venue")

    assert form.errors == [f"{office.venue} is saved already. Pick it from the list."]
    form.press(f"venue:{office.venue.pk}")
    assert form.boxes["venue"] == str(office.venue.pk)


def test_venue_2_the_customers_own_home_is_theirs_alone(filled, office):
    form = filled().type(venue_q="Rose House").press("look").press("new_venue")
    form.type(**{"new_venue-town": "Hill Town", "new_venue-is_home": "on"}).press("save_venue")
    home = Venue.objects.for_business(office.business).get(name="Rose House")
    assert home.customer == office.customer

    # Another customer never keeps it, nor finds it.
    other = CustomerFactory(business=office.business, name="Zebra Events")
    form.press("change_customer").type(customer_q="zebra").press("look")
    form.press(f"customer:{other.pk}")
    assert (form.boxes["venue"], form.boxes["venue_q"]) == ("", "")
    assert "That was the home of the other customer. Pick the venue again." in form.said
    form.type(venue_q="rose").press("look")
    assert "No venue matches." in form.said


def test_venue_2_a_home_needs_its_customer_first(new):
    form = new().type(venue_q="Rose House").press("look").press("new_venue")
    form.type(**{"new_venue-town": "Hill Town", "new_venue-is_home": "on"}).press("save_venue")

    assert form.errors == ["Pick the customer first."]


def test_a_venue_that_is_typed_over_or_emptied_is_picked_no_more(edit, office, dish):
    booking = office.make({dish: 1})

    form = edit(booking).type(venue_q=office.venue.name).press("look")
    assert f'value="venue:{office.venue.pk}"' in form.html
    assert form.save().errors == ["Pick the venue from the list, or add it."]

    form.type(venue_q="").save()
    assert office.saved(booking).venue is None


def test_a_new_venue_that_was_opened_and_left_empty_stops_nothing(filled, office):
    filled().type(venue_q="x").press("look").press("new_venue").type(
        **{"new_venue-name": ""}
    ).save()

    assert bookings_of(office).get().venue is None


# ---------------------------------------------------------------------------
# The items


def test_book_7_an_item_is_on_it_once_at_its_rent_of_today(filled, office, dish):
    form = filled(4)
    form.type(item_q="dish").press("look")
    assert "Dish is on it already." in form.said

    # A tap from an old list changes nothing.
    form.read(form.send(f"item:{dish.pk}"))
    assert form.pieces(dish) == "4"
    # No box holds a rent, so nobody gives a hidden discount.
    assert "rent" not in " ".join(form.boxes)
    form.type(**{f"line-{dish.pk}-rent": "1"}).save()
    line = office.look(bookings_of(office).get()).lines[0].line
    assert line.rent == Decimal("180.00")


def test_the_lines_stand_by_category_and_a_new_one_last_in_its_own(new, office):
    first, second = (ItemFactory(business=office.business).category for _ in range(2))
    form = new()
    for name, category in (("Zinc", first), ("Bowl", second), ("Axe", first)):
        form.add(office.item(1, name=name, category=category), 1)

    names = re.findall(r'<p class="lines__name">([^<]*)</p>', form.html)
    assert names == ["Zinc", "Axe", "Bowl"]


def test_an_item_of_another_business_is_never_added(new, office):
    theirs = ItemFactory()
    form = new()

    form.read(form.send(f"item:{theirs.pk}"))
    assert f"line-{theirs.pk}-pieces" not in form.boxes
    form.type(**{f"line-{theirs.pk}-pieces": "3"}).press("look")
    assert theirs.name not in form.html


@pytest.mark.parametrize("asked", ["item:", "item:x", "customer:x", "venue:x", "borrow:x", "what"])
def test_a_button_that_is_not_there_changes_nothing(filled, asked):
    form = filled()
    before = dict(form.boxes)

    form.read(form.send(asked))

    assert form.boxes == before


def test_book_18_an_item_with_no_pieces_is_left_out(filled, office, dish):
    tray = office.item(10, name="Tray")
    form = filled(4).add(tray, "")
    form.press("look")
    assert "0 pieces: it is left out." in form.said

    form.save()
    assert office.lines(bookings_of(office).get()) == {"Dish": 4}

    form = filled(0)
    assert form.save().errors == ["Add at least one item."]


def test_a_count_that_is_no_number_is_said_beside_it(filled, dish):
    form = filled("1,0").save()

    assert form.errors == ["Type the pieces as a whole number, like 48, with no commas."]
    assert form.pieces(dish) == "1,0"


# ---------------------------------------------------------------------------
# Borrowed items


def test_borrow_1_a_borrowed_item_alone_is_enough(new, office):
    form = new(f"?customer={office.customer.pk}&day=2026-12-20")
    form.type(event="Wedding").press("new_borrowed")
    (key,) = form.borrowed

    form.type(
        **{
            f"borrowed-{key}-name": "Chocolate fountain",
            f"borrowed-{key}-lender": "Sample Group",
            f"borrowed-{key}-pieces": "2",
            f"borrowed-{key}-rent": "2500",
            f"borrowed-{key}-cost": "1500",
        }
    ).save()

    (one,) = borrowed_of(*office.place, bookings_of(office).get())
    assert str(one.pk) == key
    assert (one.name, one.lender, one.pieces) == ("Chocolate fountain", "Sample Group", 2)
    assert (one.rent, one.cost) == (Decimal(2500), Decimal(1500))


def test_borrow_1_what_is_missing_is_said_and_one_with_no_pieces_asks_for_nothing(filled, office):
    form = filled().press("new_borrowed")
    (key,) = form.borrowed

    assert form.save().errors == ["Type what is borrowed.", "Type whose it is.", "Type an amount."]
    form.type(**{f"borrowed-{key}-pieces": ""}).save()
    assert borrowed_of(*office.place, bookings_of(office).get()) == []


def test_borrow_1_a_second_tap_adds_no_second_empty_one(filled):
    form = filled().press("new_borrowed").press("new_borrowed")
    (key,) = form.borrowed

    # Once something is typed in it, or it is set to 0, the next one comes.
    form.type(**{f"borrowed-{key}-name": "Arch"}).press("new_borrowed")
    assert len(form.borrowed) == 2
    form.type(**{f"borrowed-{form.borrowed[1]}-pieces": "0"}).press("new_borrowed")
    assert len(form.borrowed) == 3


def test_borrow_5_a_short_line_becomes_whole_with_one_tap(filled, office, dish):
    office.booked({dish: 8}, day=20)
    form = filled(5).press("look")
    assert "3 short." in form.said

    form.press(f"borrow:{dish.pk}")

    # The item's own line goes down by the same number, so each piece is charged once.
    (key,) = form.borrowed
    assert form.pieces(dish) == "2"
    assert form.boxes[f"borrowed-{key}-name"] == "Dish"
    assert form.boxes[f"borrowed-{key}-pieces"] == "3"
    assert form.boxes[f"borrowed-{key}-rent"] == "180"
    assert "₹900 5 pieces" in form.said
    assert "short" not in form.said
    # A second tap from an old page finds nothing short.
    form.read(form.send(f"borrow:{dish.pk}"))
    assert form.borrowed == [key]
    form.type(**{f"borrowed-{key}-lender": "Sample Group"}).save()
    assert office.short(bookings_of(office).last()) == {}


def test_borrow_5_a_line_with_none_free_is_borrowed_whole(filled, office, dish):
    office.booked({dish: 10}, day=20)
    form = filled(5).press("look").press(f"borrow:{dish.pk}")

    (key,) = form.borrowed
    assert (form.pieces(dish), form.boxes[f"borrowed-{key}-pieces"]) == ("0", "5")
    form.type(**{f"borrowed-{key}-lender": "Sample Group"}).save()
    assert office.lines(bookings_of(office).last()) == {}


# ---------------------------------------------------------------------------
# A copy


def test_book_10_a_copy_opens_with_the_customer_and_the_items_at_todays_rents(new, office, dish):
    earlier = office.make(
        {dish: 4},
        borrowed={
            uuid.uuid7(): {
                "name": "Arch",
                "lender": "Sample Group",
                "pieces": 1,
                "rent": Decimal(700),
                "cost": None,
            }
        },
    )
    office.cancel(earlier)
    edit_item(office.business, dish.pk, office.person, changes={"rent": Decimal("200.00")})

    form = new(f"?copy={earlier.pk}")

    assert form.boxes["customer"] == str(office.customer.pk)
    assert (form.pieces(dish), form.boxes["first_day"], form.boxes["event"]) == ("4", "", "")
    form.type(event="Reception", first_day="2026-12-27").press("look").save()
    made = bookings_of(office).last()
    assert made.number == earlier.number + 1
    assert office.look(made).lines[0].line.rent == Decimal("200.00")
    assert [one.name for one in borrowed_of(*office.place, made)] == ["Arch"]
    assert [one.name for one in borrowed_of(*office.place, earlier)] == ["Arch"]


def test_book_10_one_of_another_branch_is_not_found(client, new, office):
    elsewhere = Office(BranchFactory(business=office.business))
    theirs = elsewhere.make({elsewhere.item(): 1})
    address = reverse("bookings:new_estimate", args=[uuid.uuid7()])

    new()
    assert client.get(address, {"copy": theirs.pk}).status_code == 404


# ---------------------------------------------------------------------------
# Edit


@pytest.fixture
def booking(office, dish):
    """A booking of 4 dishes with a borrowed arch, on the 20th."""
    return office.booked(
        {dish: 4},
        borrowed={
            uuid.uuid7(): {
                "name": "Arch",
                "lender": "Sample Group",
                "pieces": 2,
                "rent": Decimal("700.50"),
                "cost": Decimal(500),
            }
        },
        site_manager="Ravi",
        service_staff=8,
        note="Two gates",
    )


def test_book_16_a_form_sent_back_untouched_changes_nothing(edit, office, booking):
    before = office.saved(booking)
    form = edit(booking).save()

    assert form.notices == ["Nothing changed, so nothing was saved."]
    assert form.answer.url == reverse("bookings:booking", args=[booking.pk])
    after = office.saved(booking)
    assert after.back_at == before.back_at


def test_book_15_everything_can_be_changed(edit, office, dish, booking):
    tray = office.item(20, name="Tray")
    lotus = CustomerFactory(business=office.business, name="Lotus")
    hall = VenueFactory(business=office.business, name="Lake Hall", town="Lake Town")
    (arch,) = borrowed_of(*office.place, booking)

    form = edit(booking)
    assert f"Edit booking {booking.number}" in form.said
    # Already booked, so there is no Book now.
    assert "Book now" not in form.said
    form.press("change_customer").type(customer_q="lotus").press("look")
    form.press(f"customer:{lotus.pk}").type(venue_q="lake").press("look").press(f"venue:{hall.pk}")
    form.type(event="Reception", first_day="2026-12-22", service_staff="").press("look")
    form.type(**{f"line-{dish.pk}-pieces": "0", f"borrowed-{arch.pk}-pieces": "3"}).add(tray, 6)
    form.save()

    assert form.notices == ["Saved. What changed is kept under Changes."]
    saved = office.saved(booking)
    assert (saved.customer, saved.venue, saved.event) == (lotus, hall, "Reception")
    assert (saved.first_day, saved.last_day, saved.service_staff) == (on(22), on(22), 0)
    assert (saved.loading_at, saved.back_at) == (at(21, 14), at(23, 11))
    assert (saved.site_manager, saved.note) == ("Ravi", "Two gates")
    assert office.lines(booking) == {"Dish": 0, "Tray": 6}
    assert [one.pieces for one in borrowed_of(*office.place, booking)] == [3]


def test_book_7_a_saved_line_keeps_its_rent_on_the_form(edit, office, dish, booking):
    edit_item(office.business, dish.pk, office.person, changes={"rent": Decimal("500.00")})

    assert "Dish 10 available, ₹720" in edit(booking).said


def test_book_18_a_borrowed_item_is_taken_off_with_no_pieces(edit, office, booking):
    (arch,) = borrowed_of(*office.place, booking)

    form = edit(booking).type(**{f"borrowed-{arch.pk}-pieces": "0", f"borrowed-{arch.pk}-name": ""})
    form.press("look")
    assert "0 pieces: it is taken off." in form.said
    form.save()

    assert form.answer.status_code == 302
    assert borrowed_of(*office.place, booking) == []


@pytest.mark.parametrize("looks", [0, 1])
def test_borrow_1_one_is_added_on_edit(edit, office, booking, looks):
    form = edit(booking).press("new_borrowed")
    key = form.borrowed[-1]
    # Its 1 piece stays as it is.
    form.type(**{f"borrowed-{key}-name": "Fountain", f"borrowed-{key}-rent": "2500"})
    for _look in range(looks):
        form.press("look")
    # Refused once, for whose it is.
    assert form.save().errors == ["Type whose it is."]

    form.type(**{f"borrowed-{key}-lender": "Sample Group"}).save()

    assert form.answer.status_code == 302
    there = {one.name: one for one in borrowed_of(*office.place, booking)}
    assert there.keys() == {"Arch", "Fountain"}
    fountain = there["Fountain"]
    assert (fountain.lender, fountain.pieces, fountain.rent) == ("Sample Group", 1, 2500)


@pytest.mark.parametrize("borrowed_pieces", ["3", "4"])
def test_borrow_5_a_booking_that_grows_becomes_whole_with_one_tap(
    edit, office, dish, borrowed_pieces
):
    office.booked({dish: 5})
    booking = office.booked({dish: 4})
    form = edit(booking).type(**{f"line-{dish.pk}-pieces": "8"}).press("look")
    form.press(f"borrow:{dish.pk}").press("look")
    (key,) = form.borrowed

    form.type(
        **{f"borrowed-{key}-lender": "Sample Group", f"borrowed-{key}-pieces": borrowed_pieces}
    ).save()

    assert form.answer.status_code == 302
    assert office.lines(booking) == {"Dish": 5}
    (one,) = borrowed_of(*office.place, booking)
    assert (one.name, one.pieces) == ("Dish", int(borrowed_pieces))
    assert office.short(booking) == {}


@pytest.mark.parametrize("status", [Status.CANCELLED, Status.BILLED])
def test_book_15_one_that_is_over_is_not_changed_here(client, edit, office, dish, status):
    booking = office.booked({dish: 4})
    form = edit(booking)
    if status == Status.CANCELLED:
        office.cancel(booking)
    else:
        move_to(booking, status, NOW)

    assert client.get(form.address).url == reverse("bookings:booking", args=[booking.pk])
    form.type(event="Reception").save()
    assert form.notices[-1].startswith("Not saved: it is ")
    assert form.answer.url == reverse("bookings:booking", args=[booking.pk])
    assert office.saved(booking).event == "Wedding"


def test_book_4_on_edit_every_time_moves_with_the_event(edit, office, booking):
    office.change(booking, changes={"loading_at": at(18, 9, 30)})

    form = edit(booking).type(first_day="2026-12-23").press("look")
    assert form.boxes["loading_at"] == "2026-12-21T09:30"
    # Then only what the page shows is saved, also the times that nobody touched.
    office.change(booking, changes={"back_at": at(21, 18)})
    form.save()
    assert office.saved(booking).back_at == at(24, 11)


def test_book_4_on_edit_a_time_set_back_to_what_it_was_is_saved_as_it_shows(edit, office, booking):
    form = edit(booking).type(first_day="2026-12-23").press("look")
    assert form.boxes["loading_at"] == "2026-12-22T14:00"

    # The box holds what it opened with, and still it is what the person wants.
    form.type(loading_at="2026-12-19T14:00").press("look").save()

    saved = office.saved(booking)
    assert (saved.first_day, saved.loading_at) == (on(23), at(19, 14))


def test_avail_14_a_new_time_back_that_has_passed_is_refused_beside_its_box(edit, office, dish):
    booking = office.trip({dish: 1}, at(10, 9), at(12, 18), now=at(9))

    form = edit(booking).type(back_at="2026-12-12T09:00").save()

    assert form.errors == ["This time has passed. Type the new time back."]


# ---------------------------------------------------------------------------
# Two people on one booking


def test_book_16_two_people_who_change_different_things_keep_both(edit, office, dish, booking):
    tray = office.item(20, name="Tray")
    (arch,) = borrowed_of(*office.place, booking)
    first, second = edit(booking), edit(booking)

    first.type(site_manager="Suresh", **{f"line-{dish.pk}-pieces": "3"}).add(tray, 5).save()
    second.type(note="One gate", **{f"borrowed-{arch.pk}-cost": "450"}).save()

    assert (first.answer.status_code, second.answer.status_code) == (302, 302)
    saved = office.saved(booking)
    assert (saved.site_manager, saved.note) == ("Suresh", "One gate")
    assert office.lines(booking) == {"Dish": 3, "Tray": 5}
    assert borrowed_of(*office.place, booking)[0].cost == 450


def test_book_16_when_both_changed_one_line_the_page_says_what_it_holds_now(
    edit, office, dish, booking
):
    first, second = edit(booking), edit(booking)
    first.type(**{f"line-{dish.pk}-pieces": "6"}, site_manager="Suresh").save()

    second.type(**{f"line-{dish.pk}-pieces": "2"}, note="One gate").save()

    assert second.answer.status_code == 422
    # Whose number stands in the box, and that the rest is of the other person.
    assert (
        "Dish: somebody else changed it meanwhile. It is 6 now. "
        "What you typed there still stands, and your next save keeps it. "
        "What else they changed shows here now."
    ) in second.said
    assert second.boxes["site_manager"] == "Suresh"
    # What this person typed stays, and nothing was saved.
    assert (second.pieces(dish), second.boxes["note"]) == ("2", "One gate")
    assert (office.lines(booking), office.saved(booking).note) == ({"Dish": 6}, "Two gates")
    # They know it now, so the next save is meant.
    second.save()
    assert (office.lines(booking), office.saved(booking).note) == ({"Dish": 2}, "One gate")


def test_book_16_both_added_the_same_item(edit, office, booking):
    tray = office.item(20, name="Tray")
    first, second = edit(booking).add(tray, 5), edit(booking).add(tray, 9)

    first.save()
    second.save()

    assert "Tray: somebody else changed it meanwhile. It is 5 now." in second.said
    second.save()
    assert office.lines(booking)["Tray"] == 9


def test_book_16_when_both_changed_one_box_of_a_borrowed_item(edit, office, booking):
    (arch,) = borrowed_of(*office.place, booking)
    first, second = edit(booking), edit(booking)
    first.type(**{f"borrowed-{arch.pk}-rent": "900", f"borrowed-{arch.pk}-pieces": "5"}).save()

    second.type(**{f"borrowed-{arch.pk}-rent": "800"}).save()

    assert "Arch: somebody else changed it meanwhile. Rent: ₹900 now." in second.said
    # The box that only the first one changed shows it now, so the next save keeps it.
    assert second.boxes[f"borrowed-{arch.pk}-pieces"] == "5"
    second.save()
    (saved,) = borrowed_of(*office.place, booking)
    assert (saved.rent, saved.pieces) == (800, 5)


def test_book_16_a_borrowed_item_that_somebody_took_off_is_said(edit, office, booking):
    (arch,) = borrowed_of(*office.place, booking)
    first, second = edit(booking), edit(booking)
    first.type(**{f"borrowed-{arch.pk}-pieces": "0"}).save()

    second.type(**{f"borrowed-{arch.pk}-rent": "800"}).save()

    assert "Arch: somebody else changed it meanwhile. It is 0 now." in second.said
    # Its next save leaves it off, so nothing is promised about the rent.
    assert "still stands" not in second.said
    assert second.boxes[f"borrowed-{arch.pk}-rent"] == "800"


@pytest.mark.parametrize("typed", [{"pieces": "5"}, {"pieces": "3", "rent": "800"}])
def test_book_16_a_borrowed_item_that_somebody_took_off_comes_back_with_the_next_save(
    edit, office, booking, typed
):
    """The first save says that it is off, so the second one is meant."""
    (arch,) = borrowed_of(*office.place, booking)
    first, second = edit(booking), edit(booking)
    first.type(**{f"borrowed-{arch.pk}-pieces": "0"}).save()
    assert borrowed_of(*office.place, booking) == []

    second.type(**{f"borrowed-{arch.pk}-{box}": value for box, value in typed.items()}).save()
    assert second.answer.status_code == 422
    assert second.problems == [
        "Arch: somebody else changed it meanwhile. It is 0 now.",
        "What you typed there still stands, and your next save keeps it.",
    ]
    second.save()

    assert second.answer.status_code == 302
    (saved,) = borrowed_of(*office.place, booking)
    assert {box: str(int(getattr(saved, box))) for box in typed} == typed
    assert (saved.pk, saved.name, saved.cost) == (arch.pk, "Arch", 500)


def test_book_16_nothing_is_promised_about_a_box_that_can_change_no_more(edit, office, booking):
    """The load left between the two saves, so the rent has no box any more (BOOK-15)."""
    (arch,) = borrowed_of(*office.place, booking)
    first, second = edit(booking), edit(booking)
    first.type(**{f"borrowed-{arch.pk}-rent": "900"}).save()
    move_to(booking, Status.OUT, NOW)

    second.type(**{f"borrowed-{arch.pk}-rent": "800"}).save()

    assert second.answer.status_code == 422
    assert second.problems == [
        "Arch: somebody else changed it meanwhile. Rent: ₹900 now.",
        "Not kept, because it cannot change any more: Arch.",
    ]
    second.save()
    assert second.answer.status_code == 302
    assert borrowed_of(*office.place, booking)[0].rent == 900


def test_book_16_nothing_is_promised_when_only_one_of_two_boxes_stands(edit, office, booking):
    """The load left meanwhile: what the arch costs us can still change, and its rent cannot."""
    (arch,) = borrowed_of(*office.place, booking)
    first, second = edit(booking), edit(booking)
    first.type(**{f"borrowed-{arch.pk}-rent": "900", f"borrowed-{arch.pk}-cost": "450"}).save()
    move_to(booking, Status.OUT, NOW)

    second.type(**{f"borrowed-{arch.pk}-rent": "800", f"borrowed-{arch.pk}-cost": "400"}).save()

    assert second.answer.status_code == 422
    assert len(second.problems) == 2
    assert second.problems[1] == "Not kept, because it cannot change any more: Arch."
    second.save()
    (saved,) = borrowed_of(*office.place, booking)
    assert (saved.rent, saved.cost) == (900, 400)


def test_book_16_a_borrowed_item_that_somebody_took_off_stays_off_for_who_changed_the_note(
    edit, office, booking
):
    (arch,) = borrowed_of(*office.place, booking)
    first, second = edit(booking), edit(booking)
    first.type(**{f"borrowed-{arch.pk}-pieces": "0"}).save()

    second.type(note="One gate").save()

    assert second.answer.status_code == 302
    assert office.saved(booking).note == "One gate"
    assert borrowed_of(*office.place, booking) == []


def test_book_16_a_refused_form_shows_what_somebody_else_changed(edit, office, dish, booking):
    """The page would else say that the event is on the 20th, and nobody could see why the time back
    is refused."""
    tray = office.item(20, name="Tray")
    first, second = edit(booking), edit(booking)
    first.type(first_day="2026-12-25").press("look")
    first.type(**{f"line-{dish.pk}-pieces": ""}).add(tray, 5).save()

    second.type(back_at="2026-12-21T18:00").save()

    assert "Somebody else changed this meanwhile. What they changed shows here now." in second.said
    assert second.errors == ["The time back must be after the setup."]
    assert (second.boxes["first_day"], second.boxes["back_at"]) == (
        "2026-12-25",
        "2026-12-21T18:00",
    )
    assert second.pieces(tray) == "5"
    assert f"line-{dish.pk}-pieces" not in second.boxes
    second.type(back_at="2026-12-26T18:00").save()
    assert second.answer.status_code == 302
    assert office.saved(booking).back_at == at(26, 18)
    assert office.lines(booking) == {"Dish": 0, "Tray": 5}


@pytest.mark.parametrize("box", ["line", "pieces", "rent", "cost"])
def test_book_16_a_hidden_box_that_holds_no_number_saves_nothing_unseen(
    edit, office, dish, booking, box
):
    """No page of ours sends this. The form then says what is there now, like after somebody else's
    change, and the next save goes through."""
    (arch,) = borrowed_of(*office.place, booking)
    name = f"line-{dish.pk}-pieces" if box == "line" else f"borrowed-{arch.pk}-{box}"
    form = edit(booking).type(**{name: "3", f"initial-{name}": "x"}).save()

    assert form.answer.status_code == 422
    assert "somebody else changed it meanwhile." in form.said
    assert office.lines(booking) == {"Dish": 4}

    form.save()
    assert form.answer.status_code == 302
    (saved,) = borrowed_of(*office.place, booking)
    now = office.lines(booking)["Dish"] if box == "line" else getattr(saved, box)
    assert now == 3


def test_borrow_1_one_that_was_never_saved_is_a_new_one_whatever_its_hidden_boxes_say(
    edit, office, booking
):
    form = edit(booking).press("new_borrowed")
    (key,) = {key for key in form.borrowed} - {
        str(one.pk) for one in borrowed_of(*office.place, booking)
    }
    typed = {"name": "Lamp", "lender": "Sample Group", "pieces": "2", "rent": "50"}
    opened = {f"initial-borrowed-{key}-{box}": value for box, value in typed.items()}
    form.type(**opened, **{f"initial-borrowed-{key}-cost": ""})
    form.type(**{f"borrowed-{key}-{box}": value for box, value in typed.items()})

    form.type(**{f"borrowed-{key}-cost": "20"}).save()

    assert form.answer.status_code == 302
    saved = {one.name: (one.pieces, one.cost) for one in borrowed_of(*office.place, booking)}
    assert saved["Lamp"] == (2, 20)


def test_book_16_one_person_alone_is_never_told_of_somebody_else(edit, office, dish, booking):
    tray = office.item(20, name="Tray")
    office.booked({dish: 5})

    form = edit(booking).add(tray, 0).type(**{f"line-{dish.pk}-pieces": "9"}).save()

    assert "Not saved: some pieces are short." in form.said
    assert "Somebody else" not in form.said


# ---------------------------------------------------------------------------
# The longest load


def test_book_25_the_longest_load_is_never_too_long_to_send(client, edit, office, settings):
    """Django refuses a form of more than 1,000 boxes, and everything typed would be lost."""
    # The numbers of the rule, so other ones in the code are seen.
    most_items, most_borrowed = 300, 30
    category = ItemFactory(business=office.business).category
    items = [office.item(5, name=f"Plate {n}", category=category) for n in range(most_items)]
    one_more = office.item(5, name="Vase", category=category)
    borrowed = {
        uuid.uuid7(): {
            "name": f"Arch {n}",
            "lender": "Sample Group",
            "pieces": 1,
            "rent": Decimal(10),
            "cost": None,
        }
        for n in range(most_borrowed)
    }
    booking = office.make(dict.fromkeys(items, 1), borrowed=borrowed)

    form = edit(booking).press("change_customer").press("new_customer")
    form.type(venue_q="x").press("look").press("new_venue")
    assert len(form.boxes) + 1 < settings.DATA_UPLOAD_MAX_NUMBER_FIELDS

    # One more would be, so it is said before, and nothing is lost.
    form.read(form.send(f"item:{one_more.pk}"))
    assert form.errors == ["One estimate holds at most 300 items."]
    form.press("new_borrowed")
    assert form.errors == ["One estimate holds at most 30 borrowed items."]
    form = edit(booking).type(**{f"line-{item.pk}-pieces": "2" for item in items}).save()
    assert form.answer.status_code == 302
    lines = office.look(booking).lines
    assert sum(one.line.pieces for one in lines) == 2 * most_items


def test_book_25_a_page_that_never_asked_the_button_is_refused_too(filled, office, monkeypatch):
    """Two people each add the last item that fits, or somebody sends a longer form."""
    monkeypatch.setattr(services, "MOST_ITEMS", 1)
    form = filled().add(office.item(5, name="Vase"), 1).save()

    assert form.answer.status_code == 422
    assert "One estimate holds at most 300 items." in form.said
    assert not bookings_of(office).exists()


def test_book_9_a_short_line_can_be_looked_at_again(new, office, dish):
    """The pieces can come free while the form is open, and Book now is shut until it looks."""
    other = office.booked({dish: 7})
    form = new("?day=2026-12-20").add(dish, 8).press("look")
    assert "5 short." in form.said
    office.cancel(other)

    form.press("look")

    assert "short" not in form.said


def test_role_18_the_form_says_who_reads_the_note_and_what_is_for_the_godown(new):
    """The godown opens the booking with both, and sees no money."""
    said = new().said

    assert "Note, if any The godown reads it too, so write no price here." in said
    assert "It is printed on the Loading Sheet, like: Bring the long table. Write no price" in said


def test_book_19_what_is_typed_for_the_godown_on_several_lines_stays_so(filled, edit, office):
    """In one line, "Ladder 1" and "Extension boards 3" would be read as 1 extension board."""
    # A browser ends each line with two characters, so 200 letters come as more. They still fit.
    long = "x" * 172
    sent = f"Ladder 1\r\n\r\nExtension  boards 3\r\n{long}"
    kept = f"Ladder 1\nExtension boards 3\n{long}"
    assert len(sent) > len(kept) == 200

    filled().type(for_godown=sent).save()

    (made,) = bookings_of(office)
    assert made.for_godown == kept
    # Opened and saved again, nothing changed.
    assert edit(made).save().notices == ["Nothing changed, so nothing was saved."]


def test_book_16_two_lines_for_the_godown_are_no_change_by_somebody_else(edit, office, dish):
    """A browser with no script ends each line with two characters, a saved text with one."""
    form = edit(office.booked({dish: 4}, for_godown="Ladder 1\nExtension boards 3"))
    form.boxes = {name: value.replace("\n", "\r\n") for name, value in form.boxes.items()}

    form.type(**{f"line-{dish.pk}-pieces": "40"}).save()

    assert form.errors != [] or form.problems != []
    assert "Somebody else" not in form.said
    assert form.boxes["for_godown"] == "Ladder 1\nExtension boards 3"


# ---------------------------------------------------------------------------
# What htmx gets


def asks(form, asked):
    answer = form.send(asked, headers=IN_A_PAGE)
    assert answer.status_code == 200
    return answer.text


def swapped(html):
    """The places of the page that an answer fills, besides the total."""
    return set(re.findall(r'id="([^"]*)" hx-swap-oob="innerHTML"', html))


def test_an_ask_while_a_person_types_brings_back_no_box_that_is_typed_in(filled, dish):
    form = filled(4)

    html = asks(form.type(**{f"line-{dish.pk}-pieces": "12"}), "look")

    assert "<html" not in html
    assert "₹2,160 12 pieces" in words(html)
    assert "2 short." in html
    assert all('type="hidden"' in box for box in re.findall(r"<input[^>]*>", html))
    assert swapped(html) == {
        "times-line",
        "times-shown",
        f"free-{dish.pk}",
        f"look-{dish.pk}",
        "found-venues",
        "found-items",
    }


def test_the_answer_about_a_customer_leaves_the_venue_to_a_person_who_types_it_meanwhile(
    new, office
):
    html = asks(new().type(venue_q="Rose"), f"customer:{office.customer.pk}")

    assert swapped(html) == {
        "times-line",
        "times-shown",
        "estimate-who",
        "found-venues",
        "found-items",
    }


def test_venue_2_the_home_of_the_other_customer_goes_from_the_open_page_too(filled, office):
    home = VenueFactory(business=office.business, customer=office.customer)
    form = filled().type(venue_q=home.name).press("look").press(f"venue:{home.pk}")
    other = CustomerFactory(business=office.business)

    html = asks(form, f"customer:{other.pk}")

    assert "estimate-venue" in swapped(html)
    assert 'name="venue_q" value=""' in html
    assert "That was the home of the other customer. Pick the venue again." in words(html)


def test_venue_2_the_words_that_ask_for_the_customer_go_once_one_is_picked(new, office):
    form = new().type(venue_q="Rose House").press("look").press("new_venue")
    form.type(**{"new_venue-town": "Hill Town", "new_venue-is_home": "on"}).press("save_venue")
    assert form.errors == ["Pick the customer first."]

    html = asks(form, f"customer:{office.customer.pk}")

    assert "estimate-venue-more" in swapped(html)
    assert 'value="Hill Town"' in html
    assert "Pick the customer first." not in html


def test_an_ask_makes_as_many_queries_for_many_items_as_for_few(new, office):
    def queries_of(form):
        with CaptureQueriesContext(connection) as made:
            asks(form, "look")
        return len(made)

    form = new("?day=2026-12-20")
    for n in range(2):
        form.add(office.item(5, name=f"Plate {n}"), 1)
    few = queries_of(form)
    for n in range(2, 8):
        form.add(office.item(5, name=f"Plate {n}"), 1)

    assert queries_of(form) == few


def test_book_4_a_time_set_by_hand_is_kept_in_mind_by_every_answer(filled):
    """The next ask is about the event's date, and then the time must move with it."""
    form = filled()

    html = asks(form.type(loading_at="2026-12-18T09:30"), "look")

    assert 'name="by_hand" value="loading_at"' in html
    assert 'name="shown-loading_at" value="2026-12-18T09:30"' in html


def test_an_ask_brings_the_times_back_only_when_they_moved(filled):
    form = filled()

    html = asks(form.type(first_day="2026-12-25"), "look")

    assert "estimate-times" in swapped(html)
    assert 'value="2026-12-24T14:00"' in html
    assert 'name="first_day"' not in html


def test_a_new_line_is_put_last_in_its_category(new, office, dish):
    html = asks(new().type(item_q="dish"), f"item:{dish.pk}")

    category = categories_of(office.business)[0]
    assert f'hx-swap-oob="beforeend:#lines-{category.pk}"' in html
    assert f'name="line-{dish.pk}-pieces" value="1"' in html
    # The search is empty again, for the next one.
    assert re.search(r'name="item_q" value=""', html)


def test_a_borrowed_line_comes_with_its_own_line_again(filled, office, dish):
    office.booked({dish: 8}, day=20)

    html = asks(filled(5), f"borrow:{dish.pk}")

    assert f'<div id="line-{dish.pk}" hx-swap-oob="innerHTML">' in html
    assert html.count(f'id="line-{dish.pk}"') == 1
    assert 'hx-swap-oob="beforeend:#borrowed-lines"' in html


def test_a_refused_save_comes_back_as_the_form_alone(filled):
    form = filled().type(event="")

    answer = form.client.post(form.address, form.boxes, headers=IN_A_PAGE)

    assert answer.status_code == 422
    assert answer.text.strip().startswith('<form class="column" id="estimate"')
    assert "data-unsaved" in answer.text
    saved = form.client.post(form.address, form.boxes | {"event": "Wedding"}, headers=IN_A_PAGE)
    assert (saved.status_code, saved["HX-Redirect"][:10]) == (204, "/bookings/")


def test_no_purchase_price_is_on_the_form(filled, office, dish):
    """STOCK-15: Office Staff never see one."""
    edit_item(
        office.business, dish.pk, office.person, changes={"purchase_price": Decimal("7777.00")}
    )

    form = filled().type(item_q="dish").press("look")

    # Not by chance inside a random key of the page.
    assert not re.search(r"(?<![\w-])7,?777(?![\w-])", form.html)
