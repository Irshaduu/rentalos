"""The made-up bookings of the command `demo` (apps/godown/management/demo_bookings.py): at any
moment it is run, each page has something to show, and only what is meant to be wrong is."""

import io
from datetime import datetime, timedelta

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import (
    Booking,
    BookingChange,
    BookingLine,
    BorrowedItem,
    FollowUp,
    Status,
    StatusChange,
)
from apps.bookings.selectors import calls_due, look_at_bookings, to_copy
from apps.businesses.models import Business
from apps.customers.models import Kind
from apps.godown.management.commands.demo import DEMO
from apps.godown.management.demo_bookings import CORNER
from apps.godown.models import Out, ReturnCheck
from apps.godown.selectors import timetable, to_give_back
from apps.stock.models import CountChange, Price, PriceChange, Why
from apps.users.models import Role
from apps.users.selectors import people_of

pytestmark = pytest.mark.django_db

DAY = timedelta(days=1)


def india(*moment):
    return datetime(*moment, tzinfo=timezone.get_default_timezone())


MOMENTS = {
    "a morning": india(2026, 12, 24, 10, 0),
    "five past midnight on 29 February": india(2028, 2, 29, 0, 5),
    "late on the last evening of a year": india(2026, 12, 31, 23, 50),
}


class Filled:
    """The made-up business, filled at this moment."""

    def __init__(self, monkeypatch, settings, now):
        # The tests run with DEBUG off, as a server does. The laptop has it on.
        settings.DEBUG = True
        monkeypatch.setattr(timezone, "now", lambda: now)
        call_command("demo", stdout=io.StringIO())
        self.now, self.today = now, timezone.localdate(now)
        self.business = Business.objects.get(pk=DEMO)
        self.people = {one.role: one.user for one in people_of(self.business)}
        self.branch = people_of(self.business).first().branch
        self.place = (self.business, self.branch)

    def rows(self, model):
        return model.objects.for_business(self.business).for_branch(self.branch)

    def bookings(self, **which):
        return list(self.rows(Booking).filter(**which).select_related("customer", "venue"))


@pytest.mark.parametrize("now", MOMENTS.values(), ids=MOMENTS)
def test_the_bookings_fill_every_page_at_any_moment(monkeypatch, settings, client, now):
    """One test for each moment, because filling the business is slow."""
    filled = Filled(monkeypatch, settings, now)

    home_is_filled_and_red_only_where_it_should_be(filled, client)
    the_godown_and_the_calls_are_filled(filled)
    the_bookings_are_of_every_kind(filled)
    each_step_was_before_now_and_by_the_right_person(filled)
    a_later_number_is_never_older(filled)
    the_stock_was_there_before_the_bookings(filled)
    each_booking_keeps_the_rent_of_its_day(filled)


def home_is_filled_and_red_only_where_it_should_be(filled, client):
    today = filled.today
    client.force_login(filled.people[Role.OWNER])
    # Home is above the godown, so it is asked as a page (ADR-0007).
    home = client.get(reverse("home:home")).context["coming"]
    cards = [card for day in home.days for card in day.cards]
    days = [day.date for day in home.days]
    assert days[:2] == [today, today + DAY]
    assert days[-1] > today + 7 * DAY
    # Its button for what is more than two weeks ahead.
    assert home.later
    assert any(one.booking.last_day > one.booking.first_day for one in cards)
    assert any(one.booking.status == Status.OUT for one in cards)

    # One waits for pieces that come back as planned, one for a late load, and one is short.
    assert [one.comes_from.who for one in cards if one.comes_from] == ["Pearl Events"]
    assert [one.waits_for_late.days_late for one in cards if one.waits_for_late] == [2]
    short = [line for one in cards for line in one.look.short_anyway]
    assert [(line.line.item.name, line.look.short) for line in short] == [(CORNER, 2)]
    # And nothing else is red, also further ahead.
    holding = filled.bookings(status__in=[Status.BOOKED, Status.OUT])
    looks = look_at_bookings(*filled.place, holding, filled.now)
    assert sum(1 for look in looks.values() if look.short) == 2


def the_godown_and_the_calls_are_filled(filled):
    loads = timetable(*filled.place, filled.now)
    assert [one.status.word for one in loads.late] == ["Not back yet", "Not marked Out"]
    # A second trip has no time of its own (GODOWN-11).
    assert [one.at is None for one in loads.today.moves] == [True, False, False]
    assert (loads.today.going_out, loads.today.coming_back) == (2, 1)
    assert len(to_give_back(*filled.place)) == 1

    calls = calls_due(*filled.place, filled.now)
    assert [(filled.today - one.call_on).days for one in calls] == [2, 0]
    assert filled.rows(FollowUp).filter(done_at=None, call_on__gt=filled.today).exists()


def the_bookings_are_of_every_kind(filled):
    bookings = filled.bookings()
    assert len(bookings) >= 30
    # A bill comes with the made-up money.
    assert {one.status for one in bookings} == set(Status) - {Status.BILLED}
    # What is over came back, but for the late one and for what was never booked.
    over = [
        one
        for one in bookings
        if timezone.localdate(one.back_at) < filled.today and one.status != Status.CANCELLED
    ]
    assert {one.status for one in over} == {Status.BACK, Status.OUT, Status.ESTIMATE}
    assert len([one for one in over if one.status == Status.OUT]) == 1

    estimates = [one for one in bookings if one.status == Status.ESTIMATE]
    booked = [one for one in bookings if one.status == Status.BOOKED]
    for some in (estimates, booked):
        party = [one for one in some if one.customer.kind == Kind.PARTY]
        assert party and all(one.venue.customer == one.customer for one in party)
    assert {one.sent_on is None for one in estimates} == {True, False}
    assert {one.venue is None for one in estimates} == {True, False}
    assert {bool(one.venue.map_link) for one in booked} == {True, False}
    assert {bool(one.site_manager) for one in booked} == {True, False}
    assert {one.cost is None for one in filled.rows(BorrowedItem)} == {True, False}
    changed = filled.rows(BookingChange).filter(booking__in=booked)
    assert {row.what for row in changed} == {"event", "service_staff", "pieces"}
    # A copy has the customer and the pieces of an earlier one (BOOK-10).
    earlier = [to_copy(*filled.place, one.pk) for one in bookings if one.status == Status.BACK]
    assert [to_copy(*filled.place, one.pk) in earlier for one in estimates].count(True) == 1


def each_step_was_before_now_and_by_the_right_person(filled):
    for model in (StatusChange, BookingChange, Out, ReturnCheck):
        assert all(row.made_at <= filled.now for row in filled.rows(model))

    owner, office, godown = (
        filled.people[role] for role in (Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER)
    )
    by = {(row.status, row.made_by) for row in filled.rows(StatusChange).select_related("made_by")}
    assert by == {
        (Status.ESTIMATE, office),
        (Status.BOOKED, office),
        (Status.CANCELLED, office),
        (Status.OUT, godown),
        (Status.BACK, godown),
    }
    changes = filled.rows(BookingChange).select_related("made_by")
    assert {row.made_by for row in changes} == {owner}


def a_later_number_is_never_older(filled):
    first = {}
    for row in filled.rows(StatusChange).order_by("made_at").select_related("booking"):
        first.setdefault(row.booking.number, row.made_at)
    numbers = sorted(first)
    assert numbers == list(range(1001, 1001 + len(numbers)))
    made = [first[number] for number in numbers]
    assert made == sorted(made)


def the_stock_was_there_before_the_bookings(filled):
    first_booking = min(row.made_at for row in filled.rows(StatusChange))
    counts = filled.rows(CountChange).select_related("item")
    since = [row for row in counts if row.made_at >= first_booking]
    assert [(row.item.name, row.why) for row in since] == [(CORNER, Why.BROKEN)]
    added = {row.item_id: row.made_at for row in counts if row.why == Why.FIRST}
    assert all(row.made_at > added[row.item_id] for row in counts if row.why != Why.FIRST)


def each_booking_keeps_the_rent_of_its_day(filled):
    """BOOK-7: the newest rent is newer than every booking here."""
    # not for_branch: a price belongs to the whole business.
    prices = PriceChange.objects.for_business(filled.business).filter(price=Price.RENT)
    before = {row.item_id: row.old_amount for row in prices}
    assert all(row.made_at == filled.now for row in prices)
    lines = filled.rows(BookingLine).filter(item__in=before)
    assert {line.item_id for line in lines} == set(before)
    assert all(line.rent == before[line.item_id] for line in lines)
