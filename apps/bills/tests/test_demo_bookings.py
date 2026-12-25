"""The made-up bookings of the command `demo` (apps/bills/management/demo_bookings.py): at any
moment it is run, each page has something to show, and only what is meant to be wrong is."""

import io
from collections import Counter
from datetime import datetime, timedelta
from itertools import groupby

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.bills.accounts import accounts_page
from apps.bills.management.commands.demo import DEMO
from apps.bills.management.demo_bookings import CORNER, PAST
from apps.bills.models import FinalBill, Payment, Way, WhyBillCancelled, financial_year_of
from apps.bills.models import Kind as PaymentKind
from apps.bills.selectors import balance_on_each, bill_paper, draft_of, paid_on_each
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
from apps.godown.models import GivenBack, GoneStep, Out, ReturnCheck, SheetPrint, Step
from apps.godown.selectors import (
    damage_bill,
    gone_of,
    old_sheets,
    timetable,
    to_give_back,
    why_no_damage_bill,
)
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
    # The bill numbers begin again (BILL-12), and the month before is over since 5 minutes.
    "five past midnight on 1 April": india(2027, 4, 1, 0, 5),
    # After the shortest month, so what is over ends nearest to today.
    "the first day after 28 February": india(2027, 3, 1, 9, 0),
    # The past goes back furthest, so the stock must be older still.
    "the last day of a long month": india(2027, 8, 31, 12, 0),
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
    what_is_gone_waits_for_its_bill_or_for_a_price(filled)
    each_kind_of_money_work_waits(filled)
    every_bill_has_its_number_and_adds_up(filled)
    each_of_the_five_months_before_has_its_bills(filled)
    the_overview_has_every_kind_of_work_and_six_months(filled, client)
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
    waiting = [one.pieces for one in to_give_back(*filled.place) if one.pieces]
    assert waiting == [3]

    # One was changed after its Loading Sheet was printed (GODOWN-5).
    waiting = filled.bookings(status__in=[Status.BOOKED, Status.OUT])
    assert len(old_sheets(*filled.place, waiting)) == 1

    calls = calls_due(*filled.place, filled.now)
    assert [(filled.today - one.call_on).days for one in calls] == [2, 0]
    assert filled.rows(FollowUp).filter(done_at=None, call_on__gt=filled.today).exists()


def the_bookings_are_of_every_kind(filled):
    bookings = filled.bookings()
    assert len(bookings) >= 30
    assert {one.status for one in bookings} == set(Status)
    # What is over came back, but for the late one and for what was never booked.
    over = [
        one
        for one in bookings
        if timezone.localdate(one.back_at) < filled.today and one.status != Status.CANCELLED
    ]
    assert {one.status for one in over} == {
        Status.BACK,
        Status.BILLED,
        Status.OUT,
        Status.ESTIMATE,
    }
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
    assert {row.what for row in changed} == {"event", "service_staff", "for_godown", "pieces"}
    # A copy has the customer and the pieces of an earlier one (BOOK-10).
    earlier = [to_copy(*filled.place, one.pk) for one in bookings if one.status == Status.BILLED]
    assert [to_copy(*filled.place, one.pk) in earlier for one in estimates].count(True) == 1


def what_is_gone_waits_for_its_bill_or_for_a_price(filled):
    """GODOWN-22, GODOWN-23."""
    waits = [
        (one, gone_of(*filled.place, one, with_prices=True))
        for one in filled.bookings(status=Status.BACK)
    ]
    ready = [one for one, gone in waits if gone.rows and not gone.names_with_no_price]
    no_price = [gone for _one, gone in waits if gone.names_with_no_price]
    assert len(ready) == len(no_price) == 1
    assert damage_bill(*filled.place, ready[0], now=filled.now).gone.amount > 0
    assert no_price[0].names_with_no_price == ["Rose water sprinkler, silver, borrowed"]
    assert why_no_damage_bill(no_price[0])
    # The other one has all it takes for its final bill.
    assert not draft_of(*filled.place, ready[0]).in_the_way

    steps = Counter(row.step for row in filled.rows(GoneStep).filter(undone_at=None))
    assert set(steps) == set(Step)
    assert filled.rows(GivenBack).exists()


def each_kind_of_money_work_waits(filled):
    billed = filled.bookings(status=Status.BILLED)
    balances = balance_on_each(*filled.place, billed)
    due = [one for one in billed if balances[one.pk] > 0]
    # Long after the event, which the Overview names (OVER-2).
    assert len(due) == 2
    assert all((filled.today - one.last_day).days > 14 for one in due)
    assert [balances[one.pk] for one in billed if balances[one.pk] < 0] == [-1660]
    assert len(billed) - len(due) - 1 > 10
    # Money on bookings that were called off (BILL-22): some of it waits, and the rest was given
    # back, kept or moved.
    cancelled = filled.bookings(status=Status.CANCELLED)
    assert sorted(paid_on_each(*filled.place, cancelled).values()) == [0, 0, 4000]
    assert {one.kind for one in filled.rows(Payment)} == set(PaymentKind)
    accounts = accounts_page(*filled.place, now=filled.now)
    # Each reason why money waits: paid too much, an estimate nobody booked, and a cancelled one.
    assert {one.why for one in accounts.to_give_back} == {
        "Paid too much",
        "Date passed",
        "Cancelled",
    }
    assert len(accounts.to_give_back) == 3
    assert len(accounts.to_make) == len(accounts.due) == 2
    assert accounts.payments.days


def every_bill_has_its_number_and_adds_up(filled):
    # with corrected: the wrong ones are there too.
    payments = list(filled.rows(Payment))
    counted = [
        one for one in payments if one.corrected_at is None and one.kind == PaymentKind.RECEIVED
    ]
    assert {one.way for one in counted} == set(Way)
    assert {one.corrected_why for one in payments} == {"", "amount", "cheque_back"}
    ways = Counter(one.send_key for one in counted)
    assert set(ways.values()) == {1, 2}

    # with cancelled: its number stays used (BILL-13).
    bills = list(filled.rows(FinalBill).order_by("made_at", "number").select_related("booking"))
    cancelled = [one for one in bills if one.cancelled_at]
    assert [one.cancelled_why for one in cancelled] == [WhyBillCancelled.CAME_BACK]
    again = [one for one in bills if one.booking == cancelled[0].booking and not one.cancelled_at]
    assert len(again) == 1
    # Each financial year counts from 1, in the order they were made (BILL-12).
    for year, of_it in groupby(bills, key=lambda one: financial_year_of(day_of(one.made_at))):
        numbers = [one.number for one in of_it]
        first = f"{year % 100:02d}-{(year + 1) % 100:02d}"
        assert numbers == [f"{first}/{n:04d}" for n in range(1, len(numbers) + 1)]
    for bill in bills:
        paper = bill_paper(*filled.place, bill)
        so_far = paper.so_far
        # The details of its day were typed before it (PAPER-3).
        assert paper.details.address and paper.details.logo
        assert so_far.sums.total > 0
        assert so_far.sums.discount < so_far.sums.before_discount


def each_of_the_five_months_before_has_its_bills(filled):
    """So the last 6 months of the Overview have something to show (OVER-5)."""
    billed = Counter(one.first_day.replace(day=1) for one in filled.bookings(status=Status.BILLED))
    month = filled.today.replace(day=1)
    for _ in range(5):
        month = (month - DAY).replace(day=1)
        assert billed[month] >= 2, month
    # Nothing of it is still to come, whatever the length of the months.
    assert all(day <= 21 for _months_ago, day, _one in PAST)


def the_overview_has_every_kind_of_work_and_six_months(filled, client):
    client.force_login(filled.people[Role.OWNER])
    shown = client.get(reverse("home:overview")).context["shown"]
    # Only the business details need nobody: they are typed.
    waits = ["late", "short", "give_back", "bill", "balance", "no_price"]
    assert [need.what for need in shown.needs] == waits
    assert len(shown.months) == 6
    assert all(month.rent > 0 for month in shown.months)
    assert shown.month.items


def day_of(moment):
    return timezone.localdate(moment)


def each_step_was_before_now_and_by_the_right_person(filled):
    # with corrected, with cancelled: the wrong ones were made at a moment too.
    for model in (StatusChange, BookingChange, SheetPrint, Out, ReturnCheck, GoneStep, GivenBack):
        assert all(row.made_at <= filled.now for row in filled.rows(model))
    # with corrected, with cancelled: who made and who marked them.
    for model in (Payment, FinalBill):
        rows = list(filled.rows(model))
        assert all(row.made_at <= filled.now for row in rows)
        assert {row.made_by_id for row in rows} == {filled.people[Role.ACCOUNTANT].pk}

    owner, office, godown, accountant = (
        filled.people[role]
        for role in (Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER, Role.ACCOUNTANT)
    )
    by = {(row.status, row.made_by) for row in filled.rows(StatusChange).select_related("made_by")}
    assert by == {
        (Status.ESTIMATE, office),
        (Status.BOOKED, office),
        (Status.CANCELLED, office),
        (Status.OUT, godown),
        (Status.BACK, godown),
        (Status.BILLED, accountant),
        # Its final bill was cancelled.
        (Status.BACK, accountant),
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
    added = {row.item_id: row.made_at for row in counts if row.why == Why.FIRST}
    assert max(added.values()) < first_booking
    # What broke in the godown, what the final bills charged, and what came back after them.
    since = {row.why for row in counts if row.made_at >= first_booking}
    assert since >= {Why.BROKEN, Why.CHARGED, Why.BILL_CANCELLED, Why.CAME_BACK}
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
