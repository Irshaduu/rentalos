"""The pages of the bookings (docs/SCREENS.md; docs/rules/bookings.md, availability.md, roles.md).

The rules are tested at the services and selectors. Here: the pages, with htmx and without, and what
each role gets on them. It is Saturday 12 December 2026, 10 in the morning.
"""

import re
import uuid
from decimal import Decimal
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.bookings import selectors
from apps.bookings.cards import Card, card_sources
from apps.bookings.models import FollowUp, Status, Venue
from apps.bookings.permissions import PERMISSIONS
from apps.bookings.selectors import booking_changes
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import VenueFactory, move_to
from apps.core.tests.page_reader import boxes_of, main_of, notices, without_random_digits, words
from apps.customers.tests.factories import CustomerFactory
from apps.users.models import Role

LIST = "/bookings/"
IN_A_BOX = {"HX-Request": "true"}
MAP = "https://maps.app.goo.gl/sample"

EVERYONE = {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF, Role.GODOWN_MANAGER}
SEE_MONEY = {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF}
SELLERS = {Role.OWNER, Role.OFFICE_STAFF}

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def dish(office):
    return office.item(10, name="Dish", rent=Decimal("180.00"))


def address_of(booking, page="booking", *more):
    return reverse(f"bookings:{page}", args=[booking.pk, *more])


def said_on(client, booking):
    return words(main_of(client.get(address_of(booking)).text))


# ---------------------------------------------------------------------------
# Who may do what


def test_role_18_and_role_20_to_25_and_role_44_to_46_each_permission_has_its_roles():
    assert PERMISSIONS == {
        "open_booking": EVERYONE,
        "see_bookings": SEE_MONEY,
        "see_money": SEE_MONEY,
        "save_estimate": SELLERS,
        "make_booking": SELLERS,
        "edit_booking": SELLERS,
        "cancel_booking": SELLERS,
        "send_estimate": SELLERS,
        "give_time_back": {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
        "save_map_link": {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
    }


#: What a page offers this role on an estimate with a map link: every address it may go on to.
DOORS = {
    Role.OWNER: {
        "edit",
        "estimate",
        "book",
        "call-again",
        "cancel",
        "map-link",
        "customer",
        "add-payment",
    },
    Role.OFFICE_STAFF: {
        "edit",
        "estimate",
        "book",
        "call-again",
        "cancel",
        "map-link",
        "customer",
    },
    Role.ACCOUNTANT: {"customer", "add-payment"},
    Role.GODOWN_MANAGER: {"map-link"},
}


@pytest.mark.parametrize("role", DOORS)
def test_role_8_a_booking_shows_each_role_only_its_own_doors(client, signed_in, office, dish, role):
    signed_in(role)
    office.venue.map_link = MAP
    office.venue.save()
    booking = office.make({dish: 1})

    inside = main_of(client.get(address_of(booking)).text)

    found = set(re.findall(rf"/bookings/{booking.pk}/([a-z-]+)/", inside))
    found |= {"customer"} if "/customers/" in inside else set()
    assert found == DOORS[role]


# ---------------------------------------------------------------------------
# The list


def test_the_list_shows_the_calls_then_every_booking_by_month(client, signed_in, office, dish):
    signed_in()
    office.make({dish: 2}, day=14, now=at(10, 9), event="Nikah")
    office.booked({dish: 3}, day=33)

    html = client.get(LIST).text
    said = words(html)

    assert "1 booked, 1 estimate waiting." in said
    calls = said[said.index("To call") : said.index("December 2026")]
    assert "Nikah, Mon 14 Dec ₹360 1 day late" in calls
    assert re.search(r"December 2026 .* 14 Mon .* 2 pieces Rent ₹360 Estimate", said)
    assert re.search(r"January 2027 .* 2 Sat .* 3 pieces Rent ₹540 Booked", said)
    assert f'href="{reverse("bookings:customers")}"' in html


def test_the_day_stands_once_for_its_bookings(client, signed_in, office, dish):
    signed_in()
    office.make({dish: 1}, day=20)
    office.make({dish: 1}, day=20)

    html = client.get(LIST).text

    assert html.count("<b>20</b><span>Sun</span>") == 1
    # A screen reader hears it on the second row too.
    assert html.count('<span class="sr-only">Sun 20</span>') == 1


def test_follow_3_the_accountant_gets_the_list_with_no_calls(client, signed_in, office, dish):
    signed_in(Role.ACCOUNTANT)
    office.make({dish: 1}, day=14, now=at(10, 9))

    said = words(client.get(LIST).text)

    assert "To call" not in said
    assert "₹180" in said


def test_the_search_as_it_is_typed_gets_only_what_changes(client, signed_in, office, dish):
    signed_in()
    office.make({dish: 1}, event="Nikah")
    office.booked({dish: 1}, event="Wedding")
    asked = {"q": " NIKAH ", "show": "estimate"}

    page = client.get(LIST, asked)
    part = client.get(LIST, asked, headers=IN_A_BOX)

    assert "<html" in page.text
    assert "<html" not in part.text
    assert part["HX-Replace-Url"] == "/bookings/?q=NIKAH&show=estimate"
    for html in (page.text, part.text):
        assert "Nikah," in html
        assert "Wedding," not in html
        assert "Showing 1 of 2." in words(html)
        assert re.search(r'show=estimate" aria-current="true">Estimates', html)
        assert "Open 1" in words(html)
    # The chip is kept while typing, and by the way back from the search.
    assert '<input type="hidden" name="show" value="estimate">' in page.text
    assert 'href="/bookings/?show=estimate" aria-label="Clear the search"' in page.text


def test_book_26_a_button_leads_to_what_is_older(client, signed_in, office, dish, monkeypatch):
    monkeypatch.setattr(selectors, "PART", 1)
    signed_in()
    for day in (20, 33, 34):
        office.cancel(office.booked({dish: 1}, day=day))
    asked = {"show": "cancelled"}

    html = client.get(LIST, asked).text
    assert html.count('<a class="ledger__row"') == 2
    assert "1 more before January 2027" in words(html)
    # With no script it opens the page at the first month that is new.
    older = "/bookings/?show=cancelled&amp;until=2026-12"
    assert f'href="{older}#month-2026-12" hx-get="{older}"' in html

    part = client.get(LIST, asked | {"until": "2026-12"}, headers=IN_A_BOX)
    assert "<html" not in part.text
    assert part["HX-Replace-Url"] == "/bookings/?show=cancelled&until=2026-12"
    assert part.text.count('<a class="ledger__row"') == 3
    assert "bookings-older" not in part.text


def test_book_26_the_button_keeps_the_search(client, signed_in, office, dish, monkeypatch):
    monkeypatch.setattr(selectors, "PART", 1)
    signed_in()
    for day, event in ((20, "Nikah"), (33, "Nikah"), (34, "Wedding")):
        office.cancel(office.booked({dish: 1}, day=day, event=event))

    html = client.get(LIST, {"q": "nikah", "show": "cancelled"}).text

    assert html.count('<a class="ledger__row"') == 1
    older = "/bookings/?q=nikah&amp;show=cancelled&amp;until=2026-12"
    assert f'href="{older}#month-2026-12" hx-get="{older}"' in html


def test_book_26_an_old_estimate_has_the_card_of_its_own_month(
    client, signed_in, office, dish, monkeypatch
):
    monkeypatch.setattr(selectors, "PART", 1)
    signed_in()
    for day in (13, 33):
        office.make({dish: 1}, day=day)
    monkeypatch.setattr(timezone, "now", lambda: at(40))

    html = client.get(LIST, {"show": "estimate"}).text

    assert '#month-2026-12-passed" hx-get="' in html


def test_an_empty_list_a_chip_with_nothing_and_a_search_with_nothing(
    client, signed_in, office, dish
):
    signed_in()
    empty = client.get(LIST).text
    assert "No bookings yet" in empty
    assert 'role="search"' not in empty

    office.booked({dish: 1})
    assert "Nothing is under Billed." in words(client.get(LIST, {"show": "billed"}).text)
    said = words(client.get(LIST, {"q": "<b>", "show": "billed"}).text)
    assert 'Nothing under Billed matches "<b>".' in said
    elsewhere = words(client.get(LIST, {"q": "wedding", "show": "billed"}).text)
    assert "1 under the others does." in elsewhere


# ---------------------------------------------------------------------------
# One booking


def test_the_page_shows_the_event_the_pieces_and_the_money(client, signed_in, office, dish):
    signed_in()
    booking = office.booked(
        {dish: 4},
        last_day=on(21),
        site_manager="Sample Manager",
        service_staff=8,
        contact_name="Sample Uncle",
        contact_phone="+919000000001",
        note="They call on Friday",
        for_godown="Bring the long table",
    )

    said = said_on(client, booking)

    for line in (
        "Booking 1001 Booked In 8 days",
        "Wedding, Sun 20 Dec 2026",
        "Loading Sat 19 Dec, 2:00 PM Setup Sat 19 Dec, 4:00 PM Last day Mon 21 Dec 2026",
        "Back, expected Tue 22 Dec, 11:00 AM",
        "Site manager Sample Manager Service staff needed 8",
        "Contact at the venue Sample Uncle, 90000 00001",
        "Note They call on Friday For the godown Bring the long table",
        "4 in 1 item",
        "Dish ₹180 a piece Rent ₹180 Pieces 4 Amount ₹720 Pieces 4 Amount ₹720",
        "Money Rent ₹720",
    ):
        assert line in said
    assert "this cost" not in said


def test_book_19_the_lines_for_the_godown_show_as_lines_also_in_the_changes(
    client, signed_in, office, dish
):
    signed_in()
    booking = office.booked({dish: 4}, for_godown="Ladder 1\nExtension boards 3")
    office.change(booking, changes={"for_godown": "Ladder 2\nNo glass <b>jars</b>"})

    html = client.get(address_of(booking)).text

    assert "<dd>Ladder 2<br>No glass &lt;b&gt;jars&lt;/b&gt;</dd>" in html
    assert "was Ladder 1<br>Extension boards 3</span>" in html


def test_what_was_never_typed_leaves_no_empty_line(client, signed_in, office, dish):
    signed_in()
    office.customer.phone = ""
    office.customer.save()

    said = said_on(client, office.make({dish: 1}, venue=None))

    assert "Site manager Not set Service staff needed None Customer" in said
    for word in (
        *("Last day", "Contact", "Note", "For the godown", "Map", "map link", "Call Where"),
        "Changes",
    ):
        assert word not in said
    assert "It has no venue yet, and a booking needs one." in said


BORROWED = {
    "name": "Fountain",
    "lender": "Another group",
    "pieces": 2,
    "rent": Decimal("2500.00"),
    "cost": Decimal("1500.00"),
}


def test_borrow_6_the_cost_and_what_is_left_stand_at_the_end_of_the_money(
    client, signed_in, office, dish
):
    signed_in()
    stand = {**BORROWED, "name": "Stand", "cost": None}
    booking = office.make({dish: 1}, borrowed={uuid.uuid7(): BORROWED, uuid.uuid7(): stand})

    said = said_on(client, booking)

    assert "Borrowed items Fountain From Another group" in said
    assert (
        "Rent ₹10,180 Cost of what is borrowed ₹3,000 Rent less this cost ₹7,180 "
        "Not known yet, and not in the cost: Stand."
    ) in said


def test_borrow_6_a_cost_that_nobody_knows_is_never_0(client, signed_in, office, dish):
    signed_in()
    stand = {**BORROWED, "cost": None}

    said = said_on(client, office.make({dish: 1}, borrowed={uuid.uuid7(): stand}))

    assert "Cost of what is borrowed Not known yet" in said
    # Nothing is worked out from it, and it is said once.
    assert "less this cost" not in said
    assert "not in the cost" not in said


def test_borrow_6_a_cost_above_the_rent_shows_as_less_than_nothing(client, signed_in, office, dish):
    signed_in()
    dear = {**BORROWED, "cost": Decimal("4000.00")}

    said = said_on(client, office.make({dish: 1}, borrowed={uuid.uuid7(): dear}))

    assert "Rent less this cost −₹2,820" in said


def test_role_18_the_godown_manager_gets_no_word_about_money(client, signed_in, office, dish):
    signed_in(Role.GODOWN_MANAGER)
    booking = office.make({dish: 3}, borrowed={uuid.uuid7(): BORROWED})
    office.change(booking, pieces={dish.pk: Edit(3, 4)})
    office.book(booking)
    statuses = [Status.BOOKED, Status.OUT, Status.BACK, Status.BILLED]

    for status in statuses:
        move_to(booking, status, NOW)
        html = main_of(client.get(address_of(booking)).text)
        said = words(html)

        assert "6 in 2 items" in said
        assert "Dish 4" in said
        # Neither a word nor a figure, also not in the parts that nobody sees.
        assert not re.search(
            r"₹|&#8377;|rent|money|amount|cost|paid|final bill|to make|balance|180|2,?500|1,?500",
            without_random_digits(html),
            re.I,
        )


def test_role_18_why_it_was_cancelled_is_not_said_without_money(client, signed_in, office, dish):
    booking = office.booked({dish: 3})
    office.cancel(booking, why="price", note="Wants it for 5,000")

    signed_in(Role.GODOWN_MANAGER)
    godown = said_on(client, booking)
    signed_in(Role.ACCOUNTANT)
    accountant = said_on(client, booking)

    who = f"{office.person.shown_name()}, 12 Dec 2026, 10:00 AM"
    assert f"Cancelled. {who}" in godown
    assert "price" not in godown
    assert "5,000" not in godown
    assert f"Cancelled. The price was too high. Wants it for 5,000 {who}" in accountant


def test_role_18_the_changes_without_money_leave_out_the_rent(client, signed_in, office, dish):
    key = uuid.uuid7()
    booking = office.make({dish: 1}, borrowed={key: BORROWED})
    now = {**BORROWED, "rent": Decimal("2600.00"), "pieces": 3}
    office.change(booking, borrowed={key: Edit(BORROWED, now)}, changes={"event": "Nikah"})

    signed_in(Role.GODOWN_MANAGER)
    godown = said_on(client, booking)
    signed_in(Role.ACCOUNTANT)
    accountant = said_on(client, booking)

    assert "Event Nikah was Wedding" in godown
    assert "Fountain, borrowed, Pieces 3 was 2" in godown
    assert "2,600" not in godown
    assert "Fountain, borrowed, Rent ₹2,600 was ₹2,500" in accountant


def test_book_17_the_changes_stand_behind_one_tap_one_block_for_each_save(
    client, signed_in, office, dish
):
    signed_in()
    booking = office.booked({dish: 4})
    office.change(booking, changes={"note": "First"}, now=at(11, 9))
    office.change(booking, changes={"note": "Second"}, pieces={dish.pk: Edit(4, 5)}, now=at(11, 15))

    html = client.get(address_of(booking)).text

    said = words(html[html.index("<details", html.index('id="changes-title"')) :])
    name = office.person.shown_name()
    assert said.startswith(
        f"Show 3 changes Hide the changes {name}, 11 Dec 2026, 3:00 PM Note Second was First "
        f"Dish, Pieces 5 was 4 {name}, 11 Dec 2026, 9:00 AM Note First was Not set"
    )


def test_book_17_what_was_borrowed_of_an_item_is_not_taken_for_the_item(
    client, signed_in, office, dish
):
    """Borrow makes two changes in one save, about two things with one name (BORROW-5)."""
    signed_in()
    booking = office.booked({dish: 5})
    borrowed = {**BORROWED, "name": dish.name, "pieces": 3}
    office.change(
        booking, pieces={dish.pk: Edit(5, 2)}, borrowed={uuid.uuid7(): Edit({}, borrowed)}
    )

    said = said_on(client, booking)

    assert f"{dish.name}, Pieces 2 was 5 {dish.name}, borrowed, Pieces 3 was 0" in said


def test_the_card_of_an_app_above_stands_on_the_page(client, signed_in, office, dish, monkeypatch):
    user, asked = signed_in(), []

    def gone(booking, user, now):
        asked.append((booking.number, user, now))
        return [Card("components/form_problem.html", None)]

    monkeypatch.setattr(card_sources, "_sources", [gone])

    assert client.get(address_of(office.make({dish: 1}))).status_code == 200
    assert asked == [(1001, user, NOW)]


# What it waits for


def test_avail_19_a_late_load_is_in_red_with_how_many_days_and_the_way_to_it(
    client, signed_in, office, dish
):
    signed_in()
    late = office.out({dish: 8}, at(7, 9), at(9, 11))
    not_marked = office.trip({dish: 2}, at(8, 9), at(10, 11), now=at(8, 8))
    booking = office.make({dish: 9})

    html = client.get(address_of(booking)).text
    said = words(html)

    who = office.customer.name
    assert (
        f"Waits for 8 pieces, 3 days late Not back yet from {who}, booking {late.number}: 8 Dish "
        "The godown counts them when they come back."
    ) in said
    # One that nobody marked Out is another thing, and has another way out.
    assert (
        f"Waits for 1 piece, 4 days late Not marked Out for {who}, booking {not_marked.number}: "
        "1 Dish Ask the godown if it left."
    ) in said
    assert "9 short" in said
    for other in (late, not_marked):
        assert f'<a class="btn" href="{address_of(other)}"' in html


def test_avail_18_a_hand_over_is_plain_and_leads_to_the_other_booking(
    client, signed_in, office, dish
):
    signed_in(Role.GODOWN_MANAGER)
    first = office.trip({dish: 8}, at(14, 9), at(16, 11))
    second = office.trip({dish: 6}, at(16, 14), at(18, 11))

    giving, taking = (
        main_of(client.get(address_of(first)).text),
        main_of(client.get(address_of(second)).text),
    )

    who = office.customer.name
    assert f"Then pieces go to {who} Booking 1002, loading Wed 16 Dec, 2:00 PM 4 Dish" in words(
        giving
    )
    assert f"Waits for pieces from {who} Booking 1001, back Wed 16 Dec, 11:00 AM 4 Dish" in words(
        taking
    )
    assert f'<a class="hand-over" href="{address_of(second)}"' in giving
    assert f'<a class="hand-over" href="{address_of(first)}"' in taking
    assert "notice--danger" not in giving + taking


def test_avail_19_a_load_due_back_earlier_today_is_said_plainly_and_once(
    client, signed_in, office, dish
):
    signed_in()
    first = office.out({dish: 8}, at(10, 9), at(12, 9))
    estimate = office.trip({dish: 6}, at(12, 14), at(14, 11), booked=False)

    html = client.get(address_of(estimate)).text
    said = words(html)

    assert f"Booking {first.number}, due back today, 9:00 AM, not counted yet 4 Dish" in said
    assert html.count('class="hand-over"') == 1
    assert "It waits for pieces that were due back today, so it cannot be booked yet." in said
    assert " short" not in said


# ---------------------------------------------------------------------------
# Making it a booking


def test_book_12_an_estimate_becomes_a_booking_with_one_tap(client, signed_in, office, dish):
    user = signed_in()
    estimate = office.make({dish: 4})
    html = client.get(address_of(estimate)).text
    assert "Every piece is free for this trip." in html
    assert f'<form method="post" action="{address_of(estimate, "book")}">' in html

    response = client.post(address_of(estimate, "book"))

    assert response.url == address_of(estimate)
    assert notices(response) == ["It is booked. Its pieces are held from Sat 19 Dec, 2:00 PM."]
    assert office.saved(estimate).status == Status.BOOKED
    said = said_on(client, estimate)
    assert f"Booked , now Sat 12 Dec, 10:00 AM, {user.shown_name()}" in said
    assert "Make it a booking" not in said
    # The same tap sent twice says the same, and books once.
    assert notices(client.post(address_of(estimate, "book")))[-1].startswith("It is booked.")


def test_avail_13_the_refusal_names_each_item_how_many_are_short_and_who_holds_them(
    client, signed_in, office, dish
):
    signed_in()
    tray, cloth = office.item(10, name="Tray"), office.item(10, name="Cloth")
    estimate = office.make({dish: 6, tray: 11, cloth: 1})
    # While the page of the estimate is open, two others take the pieces.
    holders = [office.booked({dish: 4}), office.booked({dish: 3}, customer=_lotus(office))]

    response = client.post(address_of(estimate, "book"), follow=True)

    assert notices(response) == ["It was not booked: some pieces are short. See below."]
    assert office.saved(estimate).status == Status.ESTIMATE
    said = words(response.text)
    assert "4 pieces short Not enough, even if everything comes back:" in said
    first = f"{office.customer.name}, booking {holders[0].number}"
    lotus = f"Lotus, booking {holders[1].number} 3 booked"
    assert f"3 Dish You own 10. Held by {first} 4 booked {lotus}" in said
    assert "1 Tray You own 10. Borrow pieces" in said
    assert "Borrow pieces, or lower the estimate." in said
    for holder in holders:
        assert f'<a class="problem__holder" href="{address_of(holder)}"' in response.text
    # The way is closed until the shortage is gone.
    assert re.search(r'type="submit" disabled>.*Make it a booking', response.text)


def _lotus(office):
    return CustomerFactory(business=office.business, name="Lotus")


def test_avail_13_a_late_load_that_holds_them_is_named_with_the_way_to_it(
    client, signed_in, office, dish
):
    signed_in()
    late = office.out({dish: 8}, at(7, 9), at(9, 11))
    estimate = office.make({dish: 9})

    response = client.post(address_of(estimate, "book"), follow=True)

    said = words(response.text)
    assert "Waits for 7 pieces, 3 days late" in said
    assert f"Open booking {late.number}" in said


def test_avail_13_the_one_that_keeps_the_pieces_is_on_the_page(client, signed_in, office, dish):
    signed_in()
    office.out({dish: 8}, at(10, 9), at(12, 9))
    keeps_them = office.trip({dish: 7}, at(13, 9), at(15, 11), customer=_lotus(office))
    estimate = office.trip({dish: 6}, at(12, 14), at(14, 11), booked=False)

    said = words(client.post(address_of(estimate, "book"), follow=True).text)

    lotus = f"Lotus, booking {keeps_them.number} 7 booked"
    assert f"3 Dish You own 10. Held by {lotus} Borrow pieces" in said


def test_book_12_another_refusal_says_why(client, signed_in, office, dish):
    signed_in()
    estimate = office.make({dish: 1}, venue=None)

    assert notices(client.post(address_of(estimate, "book"))) == [
        "It was not booked. A booking needs its venue."
    ]


def test_book_12_an_estimate_whose_date_has_passed_offers_no_way_to_book_it(
    client, signed_in, office, dish
):
    signed_in()
    old = office.make({dish: 1}, day=11, now=at(5, 9))

    said = said_on(client, old)

    assert "Date passed" in said
    assert "The event's day has passed, so it cannot be booked any more." in said
    assert "Make it a booking" not in said
    assert "Call again later" not in said
    assert notices(client.post(address_of(old, "book"))) == [
        "It was not booked. This day has passed."
    ]


# ---------------------------------------------------------------------------
# A follow-up


@pytest.fixture
def call_box(client, office):
    """Opens the box of a call and sends it, with any box changed by the test."""

    def send(booking, key=None, **typed):
        address = address_of(booking, "follow_up", key or uuid.uuid7())
        boxes = {"when": "2026-12-13", "call_on": "", "said": ""} | typed
        return client.post(address, boxes, headers=IN_A_BOX)

    return send


def follow_ups(office, booking):
    theirs = FollowUp.objects.for_business(office.business).for_branch(office.branch)
    return list(theirs.filter(booking=booking).order_by("pk").values_list("call_on", "said"))


@pytest.mark.parametrize(
    ("day", "usual"),
    [
        (30, ["2026-12-13", "2026-12-15", "2026-12-19"]),
        (15, ["2026-12-13", "2026-12-15"]),
        (12, ["2026-12-12"]),
    ],
)
def test_follow_2_the_usual_days_are_never_after_the_event(
    client, signed_in, office, dish, day, usual
):
    signed_in()
    booking = office.make({dish: 1}, day=day)

    html = client.get(address_of(booking, "follow_up", uuid.uuid7()), headers=IN_A_BOX).text

    assert "<html" not in html
    assert re.findall(r'type="radio" name="when" value="([^"]*)"', html) == usual
    assert boxes_of(html, "follow-up")["when"] == usual[0]
    assert f'min="2026-12-12" max="{on(day)}"' in html


def test_follow_2_a_call_is_saved_and_the_page_says_when_the_next_one_is(
    signed_in, call_box, client, office, dish
):
    signed_in()
    booking = office.make({dish: 1}, day=30)

    response = call_box(booking, when="2026-12-15", said=" Asks  his brother ")

    assert response["HX-Redirect"] == address_of(booking)
    assert notices(response) == ["Saved. Call again on Tue 15 Dec."]
    assert follow_ups(office, booking) == [(on(14), "Asks his brother"), (on(15), "")]
    said = said_on(client, booking)
    assert "Call back on Tue 15 Dec." in said
    assert "They said: Asks his brother" in said


def test_follow_2_a_day_that_is_typed_counts_more_than_a_usual_one(
    signed_in, call_box, office, dish
):
    signed_in()
    booking = office.make({dish: 1}, day=30)

    call_box(booking, when="2026-12-13", call_on="2026-12-24")

    assert follow_ups(office, booking)[-1][0] == on(24)


def test_follow_2_two_days_are_refused_and_the_typed_one_comes_back(
    signed_in, call_box, office, dish
):
    # The browser lets only the last one stand. This is a page with no script.
    signed_in()
    booking = office.make({dish: 1}, day=30)

    refused = call_box(booking, when="2026-12-15", call_on="2026-12-24", said="Later")

    assert refused.status_code == 422
    assert "Two days were picked." in refused.text
    assert len(follow_ups(office, booking)) == 1
    boxes = boxes_of(refused.text, "follow-up")
    assert "when" not in boxes
    assert (boxes["call_on"], boxes["said"]) == ("2026-12-24", "Later")
    call_box(booking, when="", call_on=boxes["call_on"])
    assert follow_ups(office, booking)[-1][0] == on(24)


@pytest.mark.parametrize(
    ("typed", "problem"),
    [
        ({"call_on": "2026-12-11"}, "This day has passed."),
        ({"call_on": "2026-12-31"}, "Pick a day before the event, or its day."),
        ({"call_on": "soon"}, "Pick a day."),
        ({"when": ""}, "Pick a day."),
    ],
)
def test_follow_2_a_wrong_day_is_refused_beside_its_box(
    signed_in, call_box, office, dish, typed, problem
):
    signed_in()
    booking = office.make({dish: 1}, day=30)

    refused = call_box(booking, said="Later", **typed)

    assert refused.status_code == 422
    assert problem in refused.text
    assert re.search(r'name="call_on"[^>]*autofocus', refused.text)
    assert boxes_of(refused.text, "follow-up")["said"] == "Later"
    assert len(follow_ups(office, booking)) == 1


def test_follow_2_the_same_call_sent_twice_is_one_and_an_old_page_saves_nothing(
    signed_in, call_box, office, dish
):
    signed_in()
    booking, key = office.make({dish: 1}, day=30), uuid.uuid7()

    answers = [call_box(booking, key, said="Later") for _ in range(2)]
    old_page = call_box(booking, key, said="Something else")

    assert [answer["HX-Redirect"] for answer in [*answers, old_page]] == [address_of(booking)] * 3
    assert set(notices(answers[1])) == {"Saved. Call again on Sun 13 Dec."}
    assert notices(old_page)[-1].startswith("Nothing new was saved: this form was used already.")
    assert len(follow_ups(office, booking)) == 2


def test_follow_5_an_estimate_whose_date_has_passed_opens_no_call(client, signed_in, office, dish):
    signed_in()
    old = office.make({dish: 1}, day=11, now=at(5, 9))

    opened = client.get(address_of(old, "follow_up", uuid.uuid7()), headers=IN_A_BOX)

    assert opened["HX-Redirect"] == address_of(old)


def test_follow_4_a_booking_has_no_call_to_make(client, signed_in, call_box, office, dish):
    signed_in()
    booking = office.booked({dish: 1})

    opened = client.get(address_of(booking, "follow_up", uuid.uuid7()), headers=IN_A_BOX)
    sent = call_box(booking)

    assert opened["HX-Redirect"] == address_of(booking)
    assert sent.status_code == 422
    assert "It is Booked now, so there is no call to make." in sent.text


# ---------------------------------------------------------------------------
# Cancelling


def test_book_20_a_booking_is_cancelled_with_why_and_the_page_says_so(
    client, signed_in, office, dish
):
    user = signed_in()
    booking = office.booked({dish: 4}, borrowed={uuid.uuid7(): BORROWED})
    address = address_of(booking, "cancel")
    box = client.get(address, headers=IN_A_BOX).text
    # Only pieces of the stock are free again (BORROW-2).
    kept = "It is kept, but it cannot become a booking again. Copy makes a new estimate."
    assert f"Its 4 pieces are free again at once. {kept}" in words(box)

    sent = boxes_of(box, "cancel") | {"why": "price", "note": "Too much for them"}
    response = client.post(address, sent, headers=IN_A_BOX)

    assert response["HX-Redirect"] == address_of(booking)
    assert notices(response) == ["Cancelled. It is kept, with why."]
    said = said_on(client, booking)
    assert (
        "Cancelled. The price was too high. Too much for them "
        f"{user.shown_name()}, 12 Dec 2026, 10:00 AM"
    ) in said
    assert "Where it is" not in said
    # It is never opened again (BOOK-22).
    assert "Cancel this" not in said
    assert client.get(address).url == address_of(booking)
    assert notices(client.post(address, sent))[-1] == "It was cancelled already."


def test_book_22_a_cancelled_estimate_is_still_called_an_estimate(client, signed_in, office, dish):
    signed_in()
    never, booked = office.make({dish: 4}), office.booked({dish: 4})
    box = words(client.get(address_of(never, "cancel"), headers=IN_A_BOX).text)
    assert "It is kept, but it cannot become a booking. Copy makes a new estimate." in box
    for one in (never, booked):
        office.cancel(one)

    for one, called in ((never, "Estimate"), (booked, "Booking")):
        name = f"{called} {one.number}"
        assert f"{name} Cancelled" in said_on(client, one)
        # The phone's top bar says the same.
        bar = re.search(r'<p class="topbar__title".*?</p>', client.get(address_of(one)).text)
        assert words(bar[0]) == name


def test_book_20_a_cancel_needs_a_reason(client, signed_in, office, dish):
    signed_in()
    estimate = office.make({dish: 4})

    refused = client.post(address_of(estimate, "cancel"), {"note": "Hm"}, headers=IN_A_BOX)

    assert refused.status_code == 422
    assert "Pick why it is cancelled." in refused.text
    assert "free again" not in refused.text
    assert boxes_of(refused.text, "cancel")["note"] == "Hm"
    assert office.saved(estimate).status == Status.ESTIMATE


def test_book_20_one_that_left_meanwhile_is_not_cancelled(client, signed_in, office, dish):
    signed_in()
    booking = move_to(office.booked({dish: 4}), Status.OUT, NOW)

    opened = client.get(address_of(booking, "cancel"))
    refused = client.post(address_of(booking, "cancel"), {"why": "price"}, headers=IN_A_BOX)

    assert opened.url == address_of(booking)
    assert refused.status_code == 422
    assert "It has gone Out, so it cannot be cancelled." in refused.text


# ---------------------------------------------------------------------------
# The map link of a venue


@pytest.fixture
def link_box(client):
    """Opens the box of a map link, and sends it with this in its box."""

    def send(booking, typed, **more):
        address = address_of(booking, "map_link")
        boxes = boxes_of(client.get(address, headers=IN_A_BOX).text, "map-link")
        return client.post(address, boxes | {"map_link": typed} | more, headers=IN_A_BOX)

    return send


def link_of(venue):
    return Venue.objects.for_business(venue.business).get(pk=venue.pk).map_link


@pytest.mark.parametrize("role", [Role.OFFICE_STAFF, Role.GODOWN_MANAGER])
def test_venue_3_and_role_46_a_link_is_saved_for_every_booking_there(
    client, signed_in, link_box, office, dish, role
):
    signed_in(role)
    booking, other = office.booked({dish: 1}), office.booked({dish: 1})
    assert "Add a map link" in client.get(address_of(booking)).text

    response = link_box(booking, MAP)

    assert response["HX-Redirect"] == address_of(booking)
    assert notices(response) == [f"Saved. Every booking at {office.venue} has this map link now."]
    html = client.get(address_of(other)).text
    assert f'href="{MAP}" target="_blank" rel="noopener noreferrer"' in html
    assert "Change the map link" in html
    # Share sends the place in words too, with its link and no money.
    shared = unescape(re.search(r'data-share-text="([^"]*)"', html).group(1))
    assert shared == (
        f"{office.customer.name}, Wedding, Sun 20 Dec. {office.venue}. "
        f"Setup Sat 19 Dec, 4:00 PM. {MAP}"
    )


def test_venue_3_the_link_is_found_in_what_a_phone_shares(signed_in, link_box, office, dish):
    signed_in()

    # A box of one line drops the end of the line between the name and the link.
    link_box(office.booked({dish: 1}), f"Sample Hall{MAP} ")

    assert link_of(office.venue) == MAP


@pytest.mark.parametrize("typed", ["https://example.com/maps", "Sample Hall", ""])
def test_venue_3_any_other_link_is_refused(signed_in, link_box, office, dish, typed):
    signed_in()

    refused = link_box(office.booked({dish: 1}), typed)

    assert refused.status_code == 422
    assert "Paste" in refused.text
    assert boxes_of(refused.text, "map-link")["map_link"] == typed
    assert link_of(office.venue) == ""


def test_venue_3_a_link_typed_for_one_place_never_goes_to_another(
    signed_in, link_box, office, dish
):
    signed_in()
    booking, other = office.booked({dish: 1}), VenueFactory(business=office.business)
    office.change(booking, changes={"venue": other})

    refused = link_box(booking, MAP, venue=str(office.venue.pk))

    assert refused.status_code == 422
    assert "This booking has another venue now." in refused.text
    assert (link_of(office.venue), link_of(other)) == ("", "")


def test_venue_3_the_same_link_again_changes_nothing(signed_in, link_box, office, dish):
    signed_in()
    booking = office.booked({dish: 1})
    link_box(booking, MAP)

    assert notices(link_box(booking, MAP))[-1] == "Nothing changed, so nothing was saved."


def test_venue_3_with_no_venue_there_is_no_place_to_link(client, signed_in, office, dish):
    signed_in()
    estimate = office.make({dish: 1}, venue=None)

    assert client.get(address_of(estimate, "map_link")).url == address_of(estimate)


# ---------------------------------------------------------------------------
# Every page


def test_what_was_typed_is_shown_as_text_never_as_html(client, signed_in, office, dish):
    signed_in()
    bad = "<b>Bold</b> & Co"
    office.venue.name = bad
    office.venue.map_link = f"{MAP}?a=%22"
    office.venue.save()
    customer = CustomerFactory(business=office.business, name=bad)
    booking = office.make({dish: 1}, customer=customer, event=bad, note=bad, site_manager=bad)
    office.change(booking, changes={"note": f"{bad} 2"})

    for address in (LIST, address_of(booking), address_of(booking, "cancel")):
        html = client.get(address).text
        assert "<b>Bold" not in html
        assert "&lt;b&gt;Bold&lt;/b&gt; &amp; Co" in html
    assert len(booking_changes(*office.place, booking, with_money=False)) == 1
