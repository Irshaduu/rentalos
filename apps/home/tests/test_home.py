"""What Home reads: the coming events with their cards, the loads and the days of its calendar
(docs/rules/bookings.md, Home; docs/rules/availability.md, Hand-overs).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from apps.bills.tests.conftest import Till, cash
from apps.bookings.models import Status
from apps.bookings.selectors import booking_page
from apps.bookings.services import Edit, give_time_back
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import BookingFactory, move_to
from apps.businesses.tests.factories import BranchFactory
from apps.core.days import month_away
from apps.godown.selectors import timetable
from apps.home.selectors import (
    coming_events,
    day_box,
    event_card,
    loads_by_day,
    month_calendar,
)
from apps.stock.selectors import look_at_count

pytestmark = pytest.mark.django_db


@pytest.fixture
def till(db):
    return Till()


@pytest.fixture
def dish(office):
    return office.item(10, name="Dish")


@pytest.fixture
def tray(office):
    return office.item(1000, name="Tray")


@pytest.fixture
def coming(office):
    def shown(until=None, now=NOW):
        return coming_events(*office.place, now=now, until=until)

    return shown


def numbers(events):
    """The numbers of the bookings under each day."""
    return {day.date: [card.booking.number for card in day.cards] for day in events.days}


def card_of(office, booking, now=NOW):
    return event_card(*office.place, office.saved(booking), now=now)


# ---------------------------------------------------------------------------
# The coming events


def test_home_1_every_event_that_is_booked_or_out_from_today_on_by_its_first_day(
    office, tray, coming
):
    later = office.booked({tray: 1}, day=20)
    out = office.out({tray: 1}, at(11, 14), at(12, 23))
    sooner = office.booked({tray: 1}, day=14)
    # Its load leaves before the others, and its event comes last.
    last = office.booked({tray: 1}, day=25, loading_at=at(13, 9))

    # A list, because the order of the days counts too.
    assert list(numbers(coming()).items()) == [
        (on(12), [out.number]),
        (on(14), [sooner.number]),
        (on(20), [later.number]),
        (on(25), [last.number]),
    ]


@pytest.mark.parametrize("status", [Status.ESTIMATE, Status.BACK, Status.BILLED, Status.CANCELLED])
def test_home_1_nothing_but_booked_and_out_is_a_coming_event(office, coming, status):
    BookingFactory(branch=office.branch, status=status, first_day=on(20))

    assert numbers(coming()) == {}


def test_home_1_one_that_has_begun_stands_under_today_until_its_last_day(office, tray, coming):
    begun = office.make({tray: 1}, first_day=on(10), last_day=on(13), now=at(8, 9), booked=True)

    assert numbers(coming(now=at(12, 10))) == {on(12): [begun.number]}
    assert numbers(coming(now=at(13, 23))) == {on(13): [begun.number]}
    assert numbers(coming(now=at(14, 0))) == {}


def test_the_events_of_one_day_stand_in_the_order_their_loads_leave(office, tray, coming):
    late, early = (
        office.booked({tray: 1}, loading_at=at(19, hour), setup_at=at(19, 20)) for hour in (15, 9)
    )

    assert numbers(coming()) == {on(20): [early.number, late.number]}


def test_home_1_an_event_of_another_branch_or_business_never_shows(office, coming):
    for branch in (BranchFactory(business=office.business), BranchFactory()):
        BookingFactory(branch=branch, status=Status.BOOKED, first_day=on(20))

    assert numbers(coming()) == {}


def test_home_2_the_events_come_in_parts_of_two_weeks(office, tray, coming):
    for day in (26, 27, 40, 41):
        office.booked({tray: 1}, day=day)

    first = coming()
    assert list(numbers(first)) == [on(26)]
    assert (first.until, first.is_first_part) == (on(26), True)
    assert (first.later, first.next_until, first.next_day) == (3, on(40), on(27))

    second = coming(until=first.next_until)
    assert list(numbers(second)) == [on(26), on(27), on(40)]
    assert (second.later, second.next_until, second.is_first_part) == (1, on(54), False)

    last = coming(until=second.next_until)
    assert (len(last.days), last.later, last.next_until) == (4, 0, None)


def test_home_2_a_part_with_nothing_in_it_is_passed_over(office, tray, coming):
    office.booked({tray: 1}, day=45)
    office.booked({tray: 1}, day=90)

    first = coming()

    # The first part goes on to the first event there is, and the button to the next one.
    assert list(numbers(first)) == [on(45)]
    assert (first.until, first.is_first_part) == (on(54), True)
    assert first.next_until == on(96)
    assert len(coming(until=first.next_until).days) == 2


@pytest.mark.parametrize("until", [date.min, on(1), on(12)])
def test_home_2_never_less_than_the_first_part(office, tray, coming, until):
    office.booked({tray: 1}, day=26)

    assert coming(until=until) == coming()


def test_home_2_a_day_far_away_shows_all_of_them(office, tray, coming):
    office.booked({tray: 1}, day=300)

    assert (len(coming(until=date.max).days), coming(until=date.max).later) == (1, 0)


# ---------------------------------------------------------------------------
# A card


def test_the_trip_says_what_is_done_what_is_now_and_what_is_next(office, tray):
    booking = office.booked({tray: 1}, first_day=on(20), last_day=on(21))

    def trip(now):
        return tuple(card_of(office, booking, now).trip.values())

    assert trip(NOW) == ("next", "", "")
    # Its day has come, and nobody marked it Out: the loading is still what is next.
    assert trip(at(20, 9)) == ("next", "", "")
    move_to(booking, Status.OUT, at(19, 14))
    assert trip(at(19, 15)) == ("done", "next", "")
    assert trip(at(20, 9)) == trip(at(21, 23)) == ("done", "now", "")
    assert trip(at(22, 9)) == ("done", "done", "next")


@pytest.mark.parametrize(("day", "is_far"), [(12, False), (17, False), (18, True), (40, True)])
def test_an_event_six_days_away_or_more_is_far(office, tray, day, is_far):
    booking = office.booked({tray: 1}, day=day, loading_at=at(day, 12), setup_at=at(day, 14))

    assert card_of(office, booking).is_far == is_far


def test_home_1_a_card_counts_the_borrowed_pieces_too(office, dish, tray, coming):
    """The same number as on the booking's page and on the Loading Sheet."""
    fountain = {"name": "Fountain", "lender": "Lotus", "pieces": 2, "rent": 100}
    booking = office.booked({dish: 4, tray: 30}, borrowed={uuid.uuid7(): fountain})
    plain = office.booked({tray: 5}, day=21)

    assert card_of(office, booking).pieces == 36
    assert booking_page(*office.place, booking.pk, now=NOW).pieces == 36
    cards = [card for day in coming().days for card in day.cards]
    assert {card.booking.pk: card.pieces for card in cards} == {booking.pk: 36, plain.pk: 5}


def test_home_8_a_load_is_not_marked_out_from_the_day_after_it_was_due(office, dish):
    """As GODOWN-2 says it, and only until somebody marks it Out."""
    booking = office.trip({dish: 1}, at(12, 9), at(13, 11), now=at(11, 9))

    assert not event_card(*office.place, booking, now=at(12, 23)).is_not_marked_out
    assert event_card(*office.place, booking, now=at(13, 0)).is_not_marked_out
    left = move_to(booking, Status.OUT, at(13, 7))
    # Late again a day after its time back, and it did leave.
    for now in (at(13, 8), at(14, 8)):
        assert not event_card(*office.place, left, now=now).is_not_marked_out


def test_avail_18_a_card_says_what_it_waits_for_and_where_its_pieces_go(office, dish):
    first = office.trip({dish: 8}, at(14, 9), at(16, 11))
    second = office.trip({dish: 6}, at(16, 14), at(18, 11))

    giving, taking = card_of(office, first), card_of(office, second)

    assert (giving.comes_from, taking.goes_to) == (None, None)
    assert (giving.goes_to.pieces, giving.goes_to.who) == (4, office.customer.name)
    assert (taking.comes_from.pieces, taking.comes_from.who) == (4, office.customer.name)
    assert taking.waits_for_late is None


def test_avail_18_more_than_one_other_event_is_counted_not_named(office, dish, tray):
    for item in (dish, tray):
        office.trip({item: office.owned([item])[0]}, at(14, 9), at(16, 11))
    waits = office.trip({dish: 2, tray: 5}, at(16, 14), at(18, 11))

    hands = card_of(office, waits).comes_from

    assert (hands.pieces, hands.who) == (7, "2 events")


def test_avail_19_a_card_says_how_late_the_load_is_that_it_waits_for(office, dish):
    office.out({dish: 8}, at(7, 9), at(9, 11))
    office.out({dish: 2}, at(7, 9), at(10, 11))
    waits = office.make({dish: 9})
    waits.status = Status.BOOKED
    waits.save()

    card = card_of(office, waits)

    # The longest late one says how many days. Both are of one customer, and still two events.
    late = card.waits_for_late
    assert (late.pieces, late.who, late.days_late) == (9, "2 events", 3)
    assert card.look.short_anyway == []


def test_avail_17_a_count_taken_out_turns_the_card_red(office, dish):
    booking = office.booked({dish: 8})
    assert card_of(office, booking).look.short_anyway == []

    office.lose(dish, 5)

    assert card_of(office, booking).look.pieces_short_anyway == 3


# ---------------------------------------------------------------------------
# What the count box promises about Home (docs/rules/stock.md, STOCK-10)


def red_cards(office, coming, now=NOW):
    cards = [card for day in coming(until=date.max, now=now).days for card in day.cards]
    return [card for card in cards if card.look.short_anyway or card.waits_for_late]


def test_avail_17_the_count_box_says_home_shows_it_in_red_when_it_does(office, dish, coming):
    office.booked({dish: 8})

    def look(pieces):
        return look_at_count(*office.place, dish, pieces=pieces, taking=True, now=NOW)

    assert (look(2).short, look(2).red_on_home) == (None, False)
    assert (look(3).short.pieces, look(3).red_on_home) == (1, True)
    office.lose(dish, 3)
    assert len(red_cards(office, coming)) == 1


def test_home_1_and_not_for_an_event_that_is_over(office, dish, coming):
    # Nobody marked it Out, its event was yesterday, and it is due back only tomorrow.
    office.booked({dish: 8}, day=11, back_at=at(13, 11), now=at(9, 9))

    look = look_at_count(*office.place, dish, pieces=5, taking=True, now=NOW)

    assert (look.short.pieces, look.red_on_home) == (3, False)
    # On its last day it is there still.
    now = at(11, 23)
    look = look_at_count(*office.place, dish, pieces=5, taking=True, now=now)
    office.lose(dish, 5)
    assert (look.red_on_home, len(red_cards(office, coming, now))) == (True, 1)
    assert red_cards(office, coming) == []


def test_avail_19_and_not_when_a_load_of_today_brings_the_pieces(office, dish, coming):
    # Due back an hour ago and not counted, and the next one leaves this afternoon.
    office.out({dish: 6}, at(10, 9), at(12, 9))
    office.trip({dish: 4}, at(12, 14), at(14, 11), now=at(10, 8))

    look = look_at_count(*office.place, dish, pieces=2, taking=True, now=NOW)
    office.lose(dish, 2)

    assert (look.short.pieces, look.red_on_home) == (2, False)
    assert red_cards(office, coming) == []


# ---------------------------------------------------------------------------
# The loads of the Godown Manager


def loads_on(office, first=1, last=40, now=NOW):
    """The number of each load under its day of December, with what it does there."""
    found = loads_by_day(*office.place, on(first), on(last), now=now)
    return {
        (day - on(1)).days + 1: [
            (load.booking.number, load.goes_out, load.comes_back) for load in loads
        ]
        for day, loads in found.items()
    }


def test_home_3_a_load_counts_on_the_day_it_goes_out_and_on_the_day_it_comes_back(office, tray):
    booking = office.trip({tray: 1}, at(18, 14), at(21, 11))

    assert loads_on(office) == {
        18: [(booking.number, True, False)],
        21: [(booking.number, False, True)],
    }


def test_home_3_a_load_out_and_back_on_one_day_counts_once(office, tray):
    booking = office.trip({tray: 1}, at(18, 6), at(18, 23))

    assert loads_on(office) == {18: [(booking.number, True, True)]}


def test_home_3_a_load_that_left_early_counts_on_the_day_it_left(office, tray):
    booking = move_to(office.trip({tray: 1}, at(18, 14), at(21, 11)), Status.OUT, at(16, 9))

    assert list(loads_on(office)) == [16, 21]
    # Undone, it goes out as planned again.
    move_to(booking, Status.BOOKED, at(16, 10))
    assert list(loads_on(office)) == [18, 21]


def test_home_3_a_load_that_was_counted_stands_on_the_day_it_came_back(office, tray):
    booking = office.out({tray: 1}, at(8, 9), at(10, 11))
    assert list(loads_on(office)) == [8, 10]

    for status, day in ((Status.BACK, 12), (Status.BILLED, 14)):
        move_to(booking, status, at(day, 9))
        assert list(loads_on(office)) == [8, 12]


def test_home_3_a_load_that_never_left_does_not_come_back_on_a_past_day(office, tray):
    booking = office.trip({tray: 1}, at(8, 14), at(10, 11), now=at(7, 9))
    both_ways = office.trip({tray: 1}, at(9, 6), at(9, 23), now=at(7, 9))

    assert loads_on(office) == {
        8: [(booking.number, True, False)],
        9: [(both_ways.number, True, False)],
    }
    # On the day it is due back it can still leave late, so it stands there too.
    assert list(loads_on(office, now=at(10, 23))) == [8, 9, 10]


def test_home_3_only_the_loads_inside_the_days_that_were_asked_for(office, tray):
    office.trip({tray: 1}, at(18, 14), at(21, 11))
    office.trip({tray: 1}, at(18, 0), at(20, 23, 59))

    assert [list(loads_on(office, *days)) for days in ((18, 18), (19, 20), (21, 21))] == [
        [18],
        [20],
        [21],
    ]
    assert len(loads_on(office)[18]) == 2


@pytest.mark.parametrize("status", [Status.ESTIMATE, Status.CANCELLED])
def test_home_3_an_estimate_and_a_cancelled_one_have_no_load(office, status):
    BookingFactory(branch=office.branch, status=status, first_day=on(20))

    assert loads_on(office) == {}


def test_home_3_a_load_of_another_branch_or_business_never_counts(office):
    for branch in (BranchFactory(business=office.business), BranchFactory()):
        BookingFactory(branch=branch, status=Status.BOOKED, first_day=on(20))

    assert loads_on(office) == {}


def month(office, **more):
    return month_calendar(
        *office.place,
        on(12),
        now=NOW,
        first=month_away(on(12), -6),
        last=month_away(on(12), 6),
        **more,
    )


def test_home_3_and_home_4_the_calendar_counts_loads_and_leaves_a_past_day_plain(office, tray):
    office.out({tray: 1}, at(11, 9), at(12, 23))
    office.trip({tray: 1}, at(12, 14), at(14, 11))

    calendar = month(office, of_loads=True)

    assert calendar.counts_loads
    # Not the one that left yesterday: a past day is plain.
    assert {day.date.day: day.count for day in calendar.days if day.count} == {12: 2, 14: 1}


# ---------------------------------------------------------------------------
# What is still open on a past day


def signs(office, now=NOW, asked=12, **more):
    """The days of the month with a sign, each with its loads not back yet, and not marked Out."""
    calendar = month_calendar(
        *office.place,
        on(asked),
        now=now,
        first=month_away(on(12), -6),
        last=month_away(on(12), 6),
        **{"with_late_loads": True} | more,
    )
    return {
        day.date: (day.not_back, day.not_marked_out)
        for day in calendar.days
        if day.sign or day.not_back or day.not_marked_out
    }


def test_home_4_a_load_not_back_yet_marks_the_day_it_was_due(office, tray):
    office.out({tray: 1}, at(5, 9), at(9, 11))
    office.out({tray: 1}, at(6, 9), at(9, 23, 59))
    booking = office.out({tray: 1}, at(7, 9), at(11, 0))

    assert signs(office) == {on(9): (2, 0), on(11): (1, 0)}
    # Counted, nothing of it is open any more.
    office.counted(booking)
    assert signs(office) == {on(9): (2, 0)}


def test_home_4_a_load_that_nobody_marked_out_marks_the_day_it_was_due_to_leave(office, tray):
    booking = office.trip({tray: 1}, at(10, 14), at(14, 11), now=at(9, 9))
    assert signs(office) == {on(10): (0, 1)}

    # It left after all. Then it is open again from the day after it was due back.
    office.leaves(booking)
    assert signs(office) == {}
    assert signs(office, now=at(15, 0)) == {on(14): (1, 0)}


def test_home_4_a_load_whose_day_is_today_marks_nothing_yet(office, tray):
    office.out({tray: 1}, at(8, 9), at(12, 9))
    office.trip({tray: 1}, at(12, 9), at(14, 11), now=at(9, 9))

    assert signs(office) == {}
    assert signs(office, now=at(13, 0)) == {on(12): (1, 1)}


def test_home_4_and_godown_10_a_new_time_back_takes_the_sign_off(office, tray):
    booking = office.out({tray: 1}, at(8, 9), at(10, 11))
    assert signs(office) == {on(10): (1, 0)}

    give_time_back(*office.place, booking.pk, office.person, back_at=at(13, 11), now=NOW)

    assert signs(office) == {}
    assert signs(office, now=at(14, 9)) == {on(13): (1, 0)}


def test_home_4_and_godown_11_a_late_load_keeps_its_sign_while_a_second_trip_waits(office, tray):
    booking = office.trip({tray: 4}, at(8, 9), at(10, 11), now=at(7, 9))
    office.leaves(booking, now=at(8, 9))
    office.change(booking, now=at(9, 9), pieces={tray.pk: Edit(4, 6)})

    assert signs(office) == {on(10): (1, 0)}


@pytest.mark.parametrize("of_loads", [False, True])
def test_home_4_the_calendar_marks_just_the_loads_that_godown_calls_late(office, tray, of_loads):
    office.out({tray: 1}, at(1, 9), at(3, 11))
    office.out({tray: 1}, at(8, 9), at(12, 9))
    office.trip({tray: 1}, at(4, 14), at(14, 11), now=at(3, 9))
    # Its time back has passed too, and still it is open once: nobody marked it Out.
    office.trip({tray: 1}, at(5, 14), at(6, 11), now=at(3, 9))
    office.counted(office.out({tray: 1}, at(2, 9), at(4, 11)))

    late = timetable(*office.place, NOW).late
    assert len(late) == 3
    assert sorted(signs(office, of_loads=of_loads)) == sorted(move.at.date() for move in late)


def test_home_4_with_the_loads_a_past_day_counts_the_ones_still_open(office, tray):
    office.out({tray: 1}, at(8, 9), at(10, 11))
    office.trip({tray: 1}, at(10, 14), at(14, 11), now=at(9, 9))
    office.counted(office.out({tray: 1}, at(9, 9), at(10, 9)), now=at(10, 9))

    days = month(office, of_loads=True, with_late_loads=True).days

    # A past day stays plain gold or none: only its sign says that something is open.
    assert [(day.date.day, day.count, day.heat, day.sign) for day in days if day.count] == [
        (10, 2, 0, "truck"),
        (14, 1, 1, ""),
    ]


def test_home_4_a_role_that_is_not_told_gets_a_plain_day(office, tray):
    office.out({tray: 1}, at(8, 9), at(10, 11))

    assert signs(office, with_late_loads=False) == {}


def test_home_4_a_past_month_has_its_signs_and_a_later_one_none(office, tray):
    office.out({tray: 1}, at(-12, 9), at(-9, 11))

    assert signs(office, asked=-5) == {on(-9): (1, 0)}
    assert signs(office, asked=40) == {}


def test_home_4_a_load_of_another_branch_or_business_marks_nothing(office):
    for branch in (BranchFactory(business=office.business), BranchFactory()):
        BookingFactory(branch=branch, status=Status.OUT, first_day=on(8))
        BookingFactory(branch=branch, status=Status.BOOKED, first_day=on(8))

    assert signs(office) == {}


# ---------------------------------------------------------------------------
# The money that is still open on a past day


def money_signs(till, now=NOW, **more):
    """The past days of December that are marked for their money, each with why."""
    asked = {"now": now, "first": on(1), "last": on(1), "with_money": True} | more
    return {
        day.date.day: (day.sign, day.has_bill_to_make, day.has_balance_due)
        for day in month_calendar(*till.place, on(12), **asked).days
        if day.sign or day.has_bill_to_make or day.has_balance_due
    }


def counted_on(till, day):
    """A booking of 1,000 whose event was on this day, and that is Back."""
    dish = till.item(10, rent=250)
    booking = till.trip({dish: 4}, at(day - 1, 9), at(day, 20), now=at(day - 2, 9))
    till.leaves(booking, now=at(day - 1, 9))
    till.counted(booking, now=at(day, 21))
    return till.saved(booking)


def test_home_4_a_bill_to_make_and_a_balance_mark_the_day_of_the_event(till):
    booking = counted_on(till, 9)
    assert money_signs(till) == {9: ("indian-rupee", True, False)}

    till.bill(booking)
    assert money_signs(till) == {9: ("indian-rupee", False, True)}
    till.pay(booking, cash(999))
    assert money_signs(till) == {9: ("indian-rupee", False, True)}

    # Paid, the day is plain again.
    till.pay(booking, cash(1))
    assert money_signs(till) == {}


def test_home_4_an_event_of_several_days_is_marked_on_its_first_one(till):
    dish = till.item(10, rent=250)
    days = {"first_day": on(7), "last_day": on(9)}
    booking = till.make({dish: 4}, booked=True, now=at(1, 9), **days)
    till.leaves(booking, now=at(6, 9))
    till.counted(booking, now=at(10, 9))
    assert money_signs(till) == {7: ("indian-rupee", True, False)}

    till.bill(booking)
    assert money_signs(till) == {7: ("indian-rupee", False, True)}


def test_home_4_a_role_that_sees_no_money_and_availability_get_a_plain_day(till):
    counted_on(till, 9)

    assert money_signs(till, with_money=False) == {}


def test_home_4_when_both_are_true_the_sign_of_the_load_shows(till):
    counted_on(till, 9)
    till.out({till.item(5): 1}, at(8, 9), at(9, 11))

    assert money_signs(till, with_late_loads=True) == {9: ("truck", True, False)}


def test_home_4_today_and_later_have_no_sign_of_money(till):
    """An event of today can be Back already, and its day is not over."""
    counted_on(till, 9)

    assert money_signs(till, now=at(9, 22)) == {}
    assert money_signs(till, now=at(10, 0)) == {9: ("indian-rupee", True, False)}


def test_home_4_money_to_give_back_and_a_cancelled_booking_mark_nothing(till):
    booking = counted_on(till, 9)
    till.pay(booking, cash(1200))
    till.bill(booking)
    called_off = till.booked({till.item(5): 1}, day=13)
    till.cancel(called_off)

    assert money_signs(till, now=at(20, 9)) == {}


def test_home_4_the_money_of_another_branch_marks_nothing(till):
    for branch in (BranchFactory(business=till.business), BranchFactory()):
        BookingFactory(branch=branch, status=Status.BACK, first_day=on(8))

    assert money_signs(till) == {}


def test_home_7_the_calendar_of_home_goes_six_months_each_way(office):
    assert month(office).before == date(2026, 11, 1)
    assert month_away(on(12), -6) == date(2026, 6, 1)
    assert month_away(on(12), 6) == date(2027, 6, 1)


@pytest.mark.parametrize("of_loads", [False, True])
def test_a_past_month_is_read_too(office, tray, of_loads):
    office.out({tray: 1}, at(1, 9), at(3, 11))

    calendar = month_calendar(
        *office.place,
        date(2026, 11, 1),
        now=NOW,
        first=date(2026, 6, 1),
        last=date(2027, 6, 1),
        of_loads=of_loads,
    )

    assert calendar.month == date(2026, 11, 1)
    assert all(day.heat == 0 for day in calendar.days)


# ---------------------------------------------------------------------------
# One day


def box(office, day, now=NOW, **who):
    asked = {"of_loads": False, "with_late_loads": False, "with_money": False} | who
    return day_box(*office.place, day, now=now, **asked)


def rows(shown):
    return [(row.booking.number, row.status.word) for row in shown.rows]


def test_home_6_a_day_shows_its_events_and_one_of_several_days_on_each(office, tray):
    long = office.booked({tray: 1}, first_day=on(19), last_day=on(21))
    short = office.booked({tray: 1}, day=20)
    office.make({tray: 1}, day=20)

    assert rows(box(office, on(20))) == [(long.number, "Booked"), (short.number, "Booked")]
    assert rows(box(office, on(21))) == [(long.number, "Booked")]
    assert rows(box(office, on(22))) == []


def left_for(office, pieces, event_day, back_at):
    """A load that left the day before its event."""
    left_at = at(event_day - 1, 14)
    booking = office.booked(pieces, day=event_day, back_at=back_at, now=left_at)
    return move_to(booking, Status.OUT, left_at)


def test_home_6_the_owner_also_gets_a_load_that_was_due_back_then(office, tray):
    late = left_for(office, {tray: 1}, 9, at(11, 11))
    # Due back then too, but nobody marked it Out: it was due to leave the day before its event.
    never_left = office.booked({tray: 1}, day=10, back_at=at(11, 11), now=at(8, 9))

    assert rows(box(office, on(11))) == []
    owners = box(office, on(11), with_late_loads=True)
    assert rows(owners) == [(late.number, "Not back yet")]
    assert owners.has_late_load
    # On the day of its event it stands once, for everybody. The other one was due to leave then,
    # and is still open.
    assert rows(box(office, on(9))) == [(late.number, "Not back yet")]
    assert rows(box(office, on(9), with_late_loads=True)) == [
        (late.number, "Not back yet"),
        (never_left.number, "Not marked Out"),
    ]
    of_the_other = box(office, on(10), with_late_loads=True)
    assert rows(of_the_other) == [(never_left.number, "Not marked Out")]
    assert not of_the_other.has_late_load


def test_home_6_the_owner_finds_in_the_box_what_the_sign_of_a_day_stands_for(office, tray):
    left_for(office, {tray: 1}, 9, at(11, 11))
    office.trip({tray: 1}, at(10, 14), at(14, 11), now=at(9, 9))
    office.trip({tray: 1}, at(11, 14), at(14, 11), now=at(9, 9))

    for of_loads in (False, True):
        for day, (not_back, not_marked_out) in signs(office, of_loads=of_loads).items():
            shown = box(office, day, of_loads=of_loads, with_late_loads=True)
            said = [row.status.word for row in shown.rows]
            assert said.count("Not back yet") == not_back
            assert said.count("Not marked Out") == not_marked_out


def test_home_6_the_day_a_load_that_never_left_was_due_back_is_plain_and_empty(office, tray):
    booking = office.trip({tray: 1}, at(8, 14), at(10, 11), now=at(7, 9))

    assert signs(office, of_loads=True) == {on(8): (0, 1)}
    assert rows(box(office, on(8), of_loads=True)) == [(booking.number, "Not marked Out")]
    assert rows(box(office, on(10), of_loads=True)) == []


def test_home_6_a_load_due_back_today_is_not_late_yet(office, tray):
    left_for(office, {tray: 1}, 9, at(12, 9))
    office.trip({tray: 1}, at(12, 9), at(14, 11), now=at(9, 9))

    assert rows(box(office, on(12), with_late_loads=True)) == []


def test_home_6_the_godown_manager_gets_the_loads_of_the_day(office, tray):
    goes = office.trip({tray: 1}, at(12, 14), at(14, 11))
    here = move_to(office.out({tray: 1}, at(9, 9), at(12, 9)), Status.BACK, at(12, 9, 30))
    out = office.out({tray: 1}, at(11, 9), at(12, 23))
    # Its event is today, and its load does not move.
    office.make({tray: 1}, first_day=on(12), now=at(9, 9), booked=True, back_at=at(13, 9))

    shown = box(office, on(12), of_loads=True)

    assert [
        (row.booking.number, row.status.word, row.status.tone, row.goes_out, row.comes_back)
        for row in shown.rows
    ] == [
        (here.number, "Back", "success", False, True),
        (goes.number, "To load", "warning", True, False),
        (out.number, "Out", "", False, True),
    ]
    assert not shown.has_late_load


def test_home_6_what_is_late_says_so_on_its_day(office, tray):
    out = office.out({tray: 1}, at(8, 9), at(10, 11))
    waits = office.trip({tray: 1}, at(10, 14), at(14, 11), now=at(9, 9))

    shown = box(office, on(10), of_loads=True)

    assert rows(shown) == [(out.number, "Not back yet"), (waits.number, "Not marked Out")]
    assert shown.has_late_load


def test_role_18_the_word_about_a_bill_needs_a_role_that_sees_money(office, tray):
    booking = move_to(office.out({tray: 1}, at(8, 9), at(10, 11)), Status.BACK, at(10, 12))

    assert rows(box(office, on(10), with_money=True)) == [(booking.number, "Bill to make")]
    assert rows(box(office, on(10), of_loads=True)) == [(booking.number, "Back")]
    move_to(booking, Status.BILLED, at(11, 9))
    assert rows(box(office, on(10), of_loads=True)) == [(booking.number, "Back")]


def test_book_2_a_day_names_the_balance_only_to_a_role_that_sees_money(till):
    dish = till.item(10, rent=Decimal(250))
    booking = till.back({dish: 4})
    till.bill(booking)

    def said(**who):
        (status,) = [row.status for row in box(till, on(20), **who).rows]
        return status.word, status.to_pay

    assert said(with_money=True) == ("Balance due", 1000)
    assert said() == ("Billed", None)
    till.pay(booking, cash(1000))
    assert said(with_money=True) == ("Paid", None)


def test_home_3_a_load_stays_on_the_day_it_came_back_when_its_bill_is_cancelled(till):
    """The booking is Back a second time then, and nothing came back that day."""
    booking = till.back({till.item(10): 4})
    bill, _now = till.bill(booking, now=at(14, 9))
    till.cancel_bill(bill, now=at(15, 9))

    loads = loads_by_day(*till.place, on(10), on(17), now=at(16, 9))

    assert {day: [load.booking.pk for load in found] for day, found in loads.items()} == {
        on(12): [booking.pk]
    }


def test_a_day_says_whether_it_is_past(office):
    assert [box(office, on(day)).is_past for day in (11, 12, 13)] == [True, False, False]
