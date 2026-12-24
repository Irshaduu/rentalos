"""What the page of one estimate or booking shows (docs/rules/bookings.md, and Hand-overs in
docs/rules/availability.md).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from decimal import Decimal

import pytest

from apps.bookings import cards
from apps.bookings.cards import Card, cards_of
from apps.bookings.models import BookingChange, BookingLine, Status, What
from apps.bookings.selectors import Blocked, booking_page
from apps.bookings.services import Edit, call_again
from apps.bookings.templatetags.bookings import after, before, day_tag
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import BookingFactory, move_to
from apps.core.sources import Sources
from apps.stock.models import Why
from apps.stock.services import change_count

pytestmark = pytest.mark.django_db


@pytest.fixture
def dish(office):
    return office.item(10, name="Dish", rent=Decimal("180.00"))


def page_of(office, booking, now=NOW, with_money=True):
    return booking_page(*office.place, booking.pk, now=now, with_money=with_money)


def lose(office, item, pieces):
    change_count(
        *office.place,
        uuid.uuid7(),
        office.person,
        item=item,
        pieces=pieces,
        why=Why.LOST,
        warned=True,
    )


# Where it is


def test_book_2_the_steps_say_who_took_each_one_and_when(office, dish):
    booking = office.make({dish: 1})
    office.book(booking, now=at(13, 9))

    steps = page_of(office, booking).steps

    assert [(step.name, step.state) for step in steps] == [
        ("Estimate", "done"),
        ("Booked", "now"),
        ("Out", "next"),
        ("Back", ""),
        ("Final bill", ""),
        ("Paid", ""),
    ]
    assert [step.change and (step.change.made_by, step.change.made_at) for step in steps] == [
        (office.person, NOW),
        (office.person, at(13, 9)),
        *[None] * 4,
    ]
    assert [step.expected for step in steps[2:4]] == [at(19, 14), at(21, 11)]


def test_book_13_one_booked_on_the_first_call_never_was_an_estimate_of_anybodys(office, dish):
    first, second = page_of(office, office.booked({dish: 1})).steps[:2]

    assert (first.state, first.change) == ("done", None)
    assert second.change.made_by == office.person


def test_a_load_that_left_says_when_and_no_longer_when_it_was_due(office, dish):
    booking = move_to(office.booked({dish: 1}), Status.OUT, at(19, 13))

    out, back = page_of(office, booking).steps[2:4]

    assert (out.state, out.change.made_at, out.expected) == ("now", at(19, 13), None)
    assert (back.state, back.expected) == ("next", at(21, 11))


def test_book_2_an_out_that_was_undone_and_marked_again_shows_the_newer_one(office, dish):
    booking = office.booked({dish: 1})
    for status, day in ((Status.OUT, 13), (Status.BOOKED, 14)):
        move_to(booking, status, at(day, 9))

    booked = page_of(office, booking).steps[1]

    assert (booked.state, booked.change.made_at) == ("now", at(14, 9))


def test_role_18_the_steps_end_at_back_without_money(office, dish):
    booking = office.booked({dish: 1})

    def steps(status):
        move_to(booking, status, at(21, 11))
        shown = page_of(office, booking, now=at(21, 12), with_money=False).steps
        return [(step.name, step.state) for step in shown]

    before = [("Estimate", "done"), ("Booked", "done"), ("Out", "done")]
    assert steps(Status.BACK) == [*before, ("Back", "now")]
    assert steps(Status.BILLED) == [*before, ("Back", "done")]


def test_book_20_a_cancelled_one_says_why_in_place_of_its_steps(office, dish):
    booking = office.booked({dish: 1})
    office.cancel(booking, why="price", note="Too much", now=at(13, 9))

    page = page_of(office, booking)

    assert page.steps == []
    assert (page.cancelled.get_why_display(), page.cancelled.note) == (
        "The price was too high",
        "Too much",
    )
    assert not page.booking.can_be_cancelled


def test_an_estimate_whose_date_has_passed_expects_nothing(office, dish):
    steps = page_of(office, office.make({dish: 1}, day=15), now=at(16)).steps

    assert [step.expected for step in steps] == [None] * 6


# What stands in the way of booking it


def test_book_12_an_estimate_says_what_stands_in_the_way(office, dish):
    assert page_of(office, office.make({dish: 10})).blocked == ""
    assert page_of(office, office.make({dish: 1}, venue=None)).blocked == Blocked.NO_VENUE
    assert page_of(office, office.make({dish: 11})).blocked == Blocked.SHORT
    old = office.make({dish: 1}, day=13)
    assert page_of(office, old, now=at(14, 9)).blocked == Blocked.DAY_PASSED
    # Its time back can pass on the day of the event itself.
    short = office.trip({dish: 1}, at(13, 8), at(13, 18), booked=False)
    assert page_of(office, short, now=at(13, 19)).blocked == Blocked.BACK_PASSED
    # A booking needs no more leave.
    assert page_of(office, office.booked({dish: 1})).blocked == ""


def test_avail_19_an_estimate_that_only_waits_for_a_load_due_today_says_so(office, dish):
    office.out({dish: 8}, at(10, 9), at(12, 9))
    estimate = office.trip({dish: 6}, at(12, 14), at(14, 11), booked=False)

    page = page_of(office, estimate)

    assert page.blocked == Blocked.DUE_TODAY
    # A plain hand-over with the number that is short, and nothing in red.
    (load,) = page.look.comes_from
    assert (load.pieces, load.hold.was_due_earlier_today) == (4, True)
    assert (page.look.short_anyway, page.look.late_loads) == ([], [])
    assert page.look.lines[0].short_in_red == 0


# Its pieces, in red and plain


def test_avail_13_each_short_item_says_how_many_and_who_holds_it(office, dish):
    first, second = office.booked({dish: 4}), office.booked({dish: 5})
    estimate = office.make({dish: 6})

    (one,) = page_of(office, estimate).look.short_anyway

    assert (one.line.item, one.look.short_anyway, one.short_in_red) == (dish, 5, 5)
    assert [hold.booking for hold in one.holders_anyway] == [first.pk, second.pk]


def test_avail_13_a_booking_with_two_loads_is_named_once_and_a_late_one_first(office, dish):
    soon = office.trip({dish: 2}, at(12, 12), at(20, 11))
    late = office.out({dish: 3}, at(8, 9), at(10, 9))
    two_loads = office.trip({dish: 4}, at(12, 11), at(21, 11))
    move_to(two_loads, Status.OUT, at(12, 9))
    lines = BookingLine.objects.for_business(office.business).for_branch(office.branch)
    lines.filter(booking=two_loads).update(pieces_out=1)
    estimate = office.trip({dish: 10}, at(12, 15), at(14, 11), booked=False)

    (one,) = page_of(office, estimate).look.short_anyway

    for holders in (one.holders, one.holders_anyway):
        assert [hold.booking for hold in holders] == [late.pk, soon.pk, two_loads.pk]


def test_avail_13_the_one_that_keeps_the_pieces_is_named_and_not_the_load_of_today(office, dish):
    comes_today = office.out({dish: 8}, at(10, 9), at(12, 9))
    keeps_them = office.trip({dish: 7}, at(13, 9), at(15, 11))
    estimate = office.trip({dish: 6}, at(12, 14), at(14, 11), booked=False)

    look = page_of(office, estimate).look

    (one,) = look.short_anyway
    assert (one.look.short, one.look.short_anyway) == (4, 3)
    assert [hold.booking for hold in one.holders_anyway] == [keeps_them.pk]
    # Today's load is said once, as a hand-over. The refusal is about every short piece, so it
    # names both.
    assert [(load.hold.booking, load.pieces) for load in look.comes_from] == [(comes_today.pk, 1)]
    assert [hold.booking for hold in one.holders] == [comes_today.pk, keeps_them.pk]


def test_avail_19_late_loads_are_named_with_their_pieces_the_longest_late_first(office, dish):
    tray = office.item(10, name="Tray")
    older = office.out({dish: 5, tray: 10}, at(3, 9), at(5, 11))
    newer = office.out({dish: 5}, at(6, 9), at(9, 11))
    booking = office.make({dish: 8, tray: 4})

    look = page_of(office, booking).look

    assert [
        (load.hold.booking, load.hold.days_late, load.items, load.pieces)
        for load in look.late_loads
    ] == [
        (older.pk, 7, [(dish, 5), (tray, 4)], 9),
        (newer.pk, 3, [(dish, 3)], 3),
    ]
    # They are in red on the lines, and are no hand-over.
    assert [one.short_in_red for one in look.lines] == [8, 4]
    assert look.comes_from == []


def test_avail_17_a_booking_that_became_short_says_so(office, dish):
    booking = office.booked({dish: 8})
    lose(office, dish, 5)

    look = page_of(office, booking).look

    assert (look.pieces_short_anyway, [one.holders_anyway for one in look.short_anyway]) == (
        3,
        [[]],
    )


def test_avail_18_both_bookings_name_the_other_with_every_item_once(office, dish):
    tray = office.item(10, name="Tray")
    first = office.trip({dish: 8, tray: 9}, at(14, 9), at(16, 11))
    second = office.trip({dish: 6, tray: 5}, at(16, 14), at(18, 11))

    (goes_to,) = page_of(office, first).look.goes_to
    (comes_from,) = page_of(office, second).look.comes_from

    assert (goes_to.hold.booking, goes_to.items) == (second.pk, [(dish, 4), (tray, 4)])
    assert (comes_from.hold.booking, comes_from.items) == (first.pk, [(dish, 4), (tray, 4)])


# Its lines and its money


def test_the_lines_stand_by_category_with_the_borrowed_ones_last(office, dish):
    tray = office.item(10, name="Tray", category=dish.category)
    borrowed = {"name": "Fountain", "lender": "Another", "pieces": 2, "rent": Decimal("2500")}
    booking = office.make({tray: 3, dish: 2}, borrowed={uuid.uuid7(): borrowed})

    page = page_of(office, booking)

    assert [(category, [one.line.item for one in rows]) for category, rows in page.groups] == [
        (dish.category, [dish, tray])
    ]
    assert [one.name for one in page.borrowed] == ["Fountain"]
    assert (page.pieces, page.item_count) == (7, 3)


def test_book_18_an_item_taken_off_is_on_no_line_and_in_no_sum(office, dish):
    tray = office.item(10, name="Tray", rent=Decimal("50.00"))
    booking = office.make({dish: 2, tray: 3})
    office.change(booking, pieces={tray.pk: Edit(3, 0)})

    page = page_of(office, booking)

    assert [one.line.item for one in page.look.lines] == [dish]
    assert (page.pieces, page.item_count, page.money.rent) == (2, 1, Decimal("360.00"))


def test_borrow_6_and_role_18_the_money_is_read_only_for_a_role_that_sees_it(office, dish):
    booking = office.make({dish: 2})
    office.change(booking, pieces={dish.pk: Edit(2, 3)})
    BookingChange.objects.for_business(office.business).for_branch(office.branch).create(
        business=office.business,
        branch=office.branch,
        booking=booking,
        what=What.RENT,
        item=dish,
        old_value="180.00",
        new_value="200.00",
        made_by=office.person,
        made_at=NOW,
    )

    with_money, without = (page_of(office, booking, with_money=see) for see in (True, False))

    assert with_money.money.rent == Decimal("540.00")
    assert without.money is None
    assert {change.what for change in with_money.changes} == {What.PIECES, What.RENT}
    assert {change.what for change in without.changes} == {What.PIECES}


def test_follow_2_the_page_says_when_to_call_and_what_was_said_last(office, dish):
    booking = office.make({dish: 1}, day=30)
    call_again(
        *office.place,
        booking.pk,
        uuid.uuid7(),
        office.person,
        call_on=on(16),
        said="After the meeting",
        now=NOW,
    )

    follow_up = page_of(office, booking).follow_up

    assert (follow_up.call_on, follow_up.last_said) == (on(16), "After the meeting")
    office.book(booking)
    assert page_of(office, booking).follow_up is None


# The cards of the apps above


def test_the_cards_of_the_apps_above_come_in_their_order(office, dish, monkeypatch):
    booking = office.make({dish: 1})
    sources = Sources()
    monkeypatch.setattr(cards, "card_sources", sources)
    assert cards_of(booking, office.person, NOW) == []

    sources.add(lambda booking, user, now: [Card("gone.html", booking.number)])
    sources.add(lambda booking, user, now: [])
    sources.add(lambda booking, user, now: [Card("paid.html", user)])

    assert cards_of(booking, office.person, NOW) == [
        Card("gone.html", booking.number),
        Card("paid.html", office.person),
    ]


# How a day and a change are said


@pytest.mark.parametrize(
    ("first", "last", "tone", "word"),
    [
        (12, 12, "today", "Today"),
        (10, 14, "today", "Today"),
        (13, 14, "tomorrow", "Tomorrow"),
        (14, 14, "later", "In 2 days"),
        (11, 11, "later", "1 day ago"),
        (8, 10, "later", "2 days ago"),
    ],
)
def test_how_near_an_event_is(monkeypatch, first, last, tone, word):
    monkeypatch.setattr("django.utils.timezone.now", lambda: NOW)

    assert day_tag(BookingFactory.build(first_day=on(first), last_day=on(last))) == (tone, word)


@pytest.mark.parametrize(
    ("what", "was", "is_now", "words"),
    [
        (What.EVENT, "Wedding", "Nikah", ("Wedding", "Nikah")),
        (
            What.FIRST_DAY,
            on(20),
            on(33),
            ("Sun 20 Dec 2026", "Sat 2 Jan 2027"),
        ),
        (What.LOADING, at(19, 14), at(20, 9, 30), ("Sat 19 Dec, 2:00 PM", "Sun 20 Dec, 9:30 AM")),
        (What.SERVICE_STAFF, 0, 12, ("0", "12")),
        (What.SITE_MANAGER, "", "Sample Manager", ("Not set", "Sample Manager")),
        (What.VENUE, None, "Hall, Sample Town", ("Not set", "Hall, Sample Town")),
        (What.CONTACT_PHONE, "+919000000001", "", ("90000 00001", "Not set")),
    ],
)
def test_book_17_a_change_is_said_in_words(what, was, is_now, words):
    kept = BookingChange.kept
    change = BookingChange(what=what, old_value=kept(was), new_value=kept(is_now))

    assert (before(change), after(change)) == words


def test_book_17_a_change_of_a_line_is_said_in_pieces_and_rupees():
    line, key = {"item_id": uuid.uuid7()}, {"borrowed_id": uuid.uuid7()}
    pieces = BookingChange(what=What.PIECES, old_value="1500", new_value="0", **line)
    cost = BookingChange(what=What.COST, old_value="", new_value="1250.50", **key)

    assert (before(pieces), after(pieces)) == ("1,500", "0")
    assert (before(cost), after(cost)) == ("Not set", "₹1,250.50")
