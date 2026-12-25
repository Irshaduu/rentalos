"""What the Overview reads (docs/rules/overview.md). It is Saturday 12 December 2026, 10 in the
morning. The page itself is tested in test_overview_page.py."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.bills.accounts import accounts_page
from apps.bills.models import Kind
from apps.bills.selectors import balances_due, received_between
from apps.bills.tests.conftest import Till, cash
from apps.bills.tests.factories import PaymentFactory
from apps.bookings.models import Status
from apps.bookings.selectors import booking_list
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import NOW, Office, at, on
from apps.businesses.tests.factories import BranchFactory
from apps.godown.selectors import timetable
from apps.home.overview import DAYS_TO_PAY, SHOWN, What, overview_of
from apps.home.selectors import coming_events
from apps.stock.services import edit_item
from apps.users.models import Role
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

pytestmark = pytest.mark.django_db

DECEMBER, NOVEMBER = date(2026, 12, 1), date(2026, 11, 1)


@pytest.fixture
def till(db):
    """An office whose business details are filled in, so nothing needs the Owner yet."""
    till = Till()
    BusinessDetailsFactory(business=till.business)
    return till


@pytest.fixture
def dish(till):
    return till.item(100, name="Dish", rent=Decimal("250.00"), purchase_price=Decimal("900.00"))


@pytest.fixture
def tray(till):
    return till.item(100, name="Tray", rent=Decimal("10.50"), purchase_price=Decimal("80.00"))


@pytest.fixture
def shown(till):
    def read(month=None, now=NOW):
        return overview_of(*till.place, now=now, month=month)

    return read


def needs(overview):
    """The kinds that need the Owner, in their order, each with its rows."""
    return {need.what: need.rows for need in overview.needs}


def rent_by_month(overview):
    return {one.first: one.rent for one in overview.months}


def billed(till, pieces, day, **typed):
    """A booking whose event was on this day of December, or before it, with its final bill."""
    booking = till.back(pieces, day=day, now=at(day - 5))
    till.bill(booking, **typed)
    return till.saved(booking)


# ---------------------------------------------------------------------------
# What needs the Owner


def test_over_2_nothing_needs_the_owner(till, dish, shown):
    till.booked({dish: 10})

    assert shown().needs == []


def test_over_2_what_needs_the_owner_stands_with_the_worst_first(till, dish, shown):
    no_price = till.item(10, name="Fountain", purchase_price=None)
    owes = billed(till, {dish: 1}, day=-20)
    to_bill = till.back({dish: 1})
    called_off = till.booked({dish: 1})
    till.pay(called_off, cash(70))
    till.cancel(called_off)
    late = till.out({dish: 5}, at(8, 10), at(10, 10))
    short = till.booked({dish: 95}, day=20)
    till.lose(dish, 5)

    found = needs(shown())

    assert list(found) == [
        What.LATE,
        What.SHORT,
        What.GIVE_BACK,
        What.BILL,
        What.BALANCE,
        What.NO_PRICE,
    ]
    assert [one.booking for one in found[What.LATE]] == [late]
    assert [one.booking for one in found[What.SHORT]] == [short]
    assert [one.booking for one in found[What.GIVE_BACK]] == [called_off]
    assert found[What.BILL] == [to_bill]
    assert [one.booking for one in found[What.BALANCE]] == [owes]
    assert found[What.NO_PRICE] == [no_price]


def test_over_2_a_late_load_is_said_the_latest_first_as_the_godown_says_it(till, dish, shown):
    two_days = till.out({dish: 1}, at(8, 10), at(10, 10))
    never_left = till.trip({dish: 1}, at(7, 10), at(20, 10), now=at(5))
    # Due back earlier today is not late yet (GODOWN-2).
    till.out({dish: 1}, at(10, 10), at(12, 8))

    late = needs(shown())[What.LATE]

    assert [(one.booking, one.days) for one in late] == [(never_left, 5), (two_days, 2)]
    godown = {move.booking.pk: move.days_late for move in timetable(*till.place, NOW).late}
    assert {one.booking.pk: one.days for one in late} == godown


def test_avail_17_a_short_booking_is_said_as_its_card_on_home_says_it(till, dish, tray, shown):
    lacking = till.booked({dish: 60}, day=16)
    till.lose(dish, 50)
    till.out({tray: 90}, at(8, 10), at(10, 10))
    waits = till.booked({tray: 20}, day=14, now=at(9))
    # A plain hand-over is no problem (AVAIL-19): it was due back earlier today.
    cloth = till.item(10, name="Cloth", purchase_price=Decimal("50.00"))
    till.out({cloth: 10}, at(10, 10), at(12, 8))
    till.booked({cloth: 10}, day=13, now=at(11))

    rows = needs(shown())[What.SHORT]

    # The first one to load first.
    assert [one.booking for one in rows] == [waits, lacking]
    assert rows[0].waits_for_late.pieces == 10
    assert rows[1].look.pieces_short_anyway == 10
    cards = {card.booking.pk: card for day in on_home(till) for card in day.cards}
    for one in rows:
        card = cards[one.booking.pk]
        assert card.look.pieces_short_in_red == one.look.pieces_short_in_red > 0
    assert sum(bool(card.look.pieces_short_in_red) for card in cards.values()) == len(rows)


def on_home(till):
    return coming_events(*till.place, now=NOW).days


def test_over_2_a_bill_to_make_waits_the_first_one_back_first(till, dish, shown):
    second = till.booked({dish: 1})
    first = till.booked({dish: 1})
    till.leaves(second)
    till.leaves(first)
    till.counted(first, now=at(12, 9))
    till.counted(second, now=NOW)

    assert [one.pk for one in needs(shown())[What.BILL]] == [first.pk, second.pk]


def test_over_2_a_bill_that_was_cancelled_is_to_make_again(till, dish, shown):
    booking = till.back({dish: 1})
    till.bill(booking)
    assert What.BILL not in needs(shown())

    till.cancel_bill(till.the_bill(booking))

    assert needs(shown())[What.BILL] == [booking]


def test_over_2_a_balance_is_said_once_the_event_is_more_than_14_days_ago(till, dish, shown):
    fourteen = billed(till, {dish: 1}, day=12 - DAYS_TO_PAY)
    fifteen = billed(till, {dish: 2}, day=12 - DAYS_TO_PAY - 1)
    paid = billed(till, {dish: 3}, day=-20)
    till.pay(paid, cash("750"))
    oldest = billed(till, {dish: 4}, day=-30)
    till.pay(oldest, cash("400"))

    due = needs(shown())[What.BALANCE]

    assert [(one.booking, one.amount, one.days) for one in due] == [
        (oldest, till.balance(oldest), 42),
        (fifteen, till.balance(fifteen), 15),
    ]
    assert due[0].amount == Decimal(600)
    # It is only not said here yet. It counts in what is to collect.
    assert fourteen in [one.booking for one in balances_due(*till.place)]


def test_over_2_the_days_after_an_event_count_from_its_last_day(till, dish, shown):
    booking = till.back({dish: 1}, first_day=on(-4), last_day=on(-2), now=at(-8))
    till.bill(booking)

    # Its first day is 16 days ago, and its last one 14.
    assert What.BALANCE not in needs(shown())


def test_paper_17_the_owner_is_reminded_of_empty_business_details(shown):
    # Without the row that the fixture `till` saves.
    office = Office()

    assert list(needs(overview_of(*office.place, now=NOW))) == [What.DETAILS]
    BusinessDetailsFactory(business=office.business)
    assert overview_of(*office.place, now=NOW).needs == []


def test_over_2_a_long_kind_shows_its_first_rows_and_keeps_the_rest(till, shown):
    names = [f"Item {n}" for n in range(SHOWN + 2)]
    for name in names:
        till.item(1, name=name, purchase_price=None)

    [need] = shown().needs

    assert [item.name for item in need.first] == names[:SHOWN]
    assert [item.name for item in need.rest] == names[SHOWN:]


# ---------------------------------------------------------------------------
# The month in money


def test_over_3_the_rent_of_the_events_of_a_month_with_what_was_borrowed(till, dish, tray, shown):
    fountain = {"name": "Fountain", "lender": "Sample Rentals", "pieces": 2, "rent": Decimal(700)}
    till.booked({dish: 10, tray: 3}, day=20, borrowed={uuid.uuid7(): fountain})
    till.back({dish: 1}, day=12)
    billed(till, {dish: 1}, day=5)
    # Loads in December, and its event is in January.
    january = till.booked({dish: 2}, day=32, loading_at=at(31, 9))

    december = shown().month

    assert december.first == DECEMBER
    assert december.rent == 2500 + Decimal("31.50") + 1400 + 250 + 250
    assert shown(january.first_day.replace(day=1)).month.rent == 500


def test_over_3_an_event_over_the_last_night_of_a_month_counts_once(till, dish, shown):
    till.booked({dish: 1}, first_day=on(31), last_day=on(32))

    assert shown().month.rent == 250
    assert shown(date(2027, 1, 1)).month.rent == 0
    assert shown().month.items[0].events == 1


def test_over_3_a_payment_counts_in_the_month_of_its_own_day(till, dish, shown):
    january = till.booked({dish: 10}, day=40)
    till.pay(january, cash("1000"), day=0)
    till.pay(january, cash("300.50"), day=1)
    till.pay(january, cash("200"), day=12)

    assert shown().month.received == Decimal("500.50")
    assert shown(NOVEMBER).month.received == 1000
    assert shown(date(2027, 1, 1)).month.received == 0


def test_over_3_what_was_given_back_is_taken_off_in_the_month_it_went(till, dish, shown):
    booking = till.booked({dish: 10})
    till.pay(booking, cash("1000"), day=-3)
    till.cancel(booking)
    PaymentFactory(
        branch=till.branch,
        booking=booking,
        kind=Kind.GIVEN_BACK,
        amount=Decimal("600"),
        paid_on=on(12),
    )

    assert shown(NOVEMBER).month.received == 1000
    assert shown().month.received == -600


@pytest.mark.parametrize("kind", [Kind.KEPT, Kind.MOVED_OUT, Kind.MOVED_IN])
def test_bill_23_money_kept_or_moved_is_no_money_received(till, dish, shown, kind):
    booking = till.booked({dish: 10})
    till.pay(booking, cash("1000"))
    till.cancel(booking)
    PaymentFactory(
        branch=till.branch,
        booking=booking,
        kind=kind,
        way="",
        amount=Decimal("400"),
        paid_on=on(12),
    )

    assert shown().month.received == 1000


def test_bill_19_a_corrected_payment_counts_once(till, dish, shown):
    booking = till.booked({dish: 10})
    [wrong], _saved_now = till.pay(booking, cash("1000"))
    till.correct(wrong, cash("100"), day=0)

    assert shown().month.received == 0
    assert shown(NOVEMBER).month.received == 100


def test_over_3_to_collect_is_every_balance_of_today_whatever_month_is_shown(till, dish, shown):
    with_a_discount = billed(till, {dish: 10}, day=5, discount="123.45")
    part_paid = billed(till, {dish: 4}, day=-20)
    till.pay(part_paid, cash("100"))
    # Money to give back is not taken off what the others owe.
    above = till.back({dish: 1})
    till.pay(above, cash("900"))
    till.bill(above)
    assert till.balance(above) == -650
    # Not billed yet, so nobody owes it.
    till.back({dish: 7})

    due = [till.balance(with_a_discount), till.balance(part_paid)]
    assert due == [Decimal("2376.55"), Decimal(900)]
    assert shown().to_collect == sum(due)
    assert shown(NOVEMBER).to_collect == sum(due)


def test_over_3_the_arrows_go_a_year_each_way(shown):
    last_year, next_year = date(2025, 12, 1), date(2027, 12, 1)

    now = shown().month
    assert (now.before, now.after, now.is_now) == (NOVEMBER, date(2027, 1, 1), True)
    oldest = shown(last_year).month
    assert (oldest.first, oldest.before, oldest.is_now) == (last_year, None, False)
    newest = shown(next_year).month
    assert (newest.first, newest.after) == (next_year, None)
    # A month that somebody types in the address.
    assert shown(date(1990, 5, 1)).month.first == last_year
    assert shown(date(9999, 12, 1)).month.first == next_year


def test_over_3_a_month_begins_at_midnight_in_india(shown):
    # Half past midnight on 1 January is still 31 December in UTC.
    assert shown(now=at(32, 0, 30)).month.first == date(2027, 1, 1)
    assert shown(now=at(31, 23, 59)).month.first == DECEMBER


# ---------------------------------------------------------------------------
# The items that earn most, and the last months


def test_over_4_the_items_that_earn_most_with_the_events_they_went_to(till, dish, tray, shown):
    plate = till.item(500, name="Plate", rent=Decimal("5.00"), purchase_price=Decimal("50.00"))
    fountain = {"name": "Fountain", "lender": "Sample Rentals", "pieces": 9, "rent": Decimal(9000)}
    till.booked({dish: 2, plate: 100}, day=20, borrowed={uuid.uuid7(): fountain})
    till.back({tray: 10, plate: 50}, day=12)
    # The event of another month.
    till.booked({tray: 90}, day=40)

    assert [(one.item, one.events, one.rent) for one in shown().month.items] == [
        (plate, 2, Decimal(750)),
        (dish, 1, Decimal(500)),
        (tray, 1, Decimal(105)),
    ]


def test_over_4_no_more_than_six_items_and_the_best_of_them(till, shown):
    items = [till.item(10, name=f"Item {n}", rent=Decimal(n)) for n in range(1, 9)]
    till.booked(dict.fromkeys(items, 1))

    assert [one.rent for one in shown().month.items] == [8, 7, 6, 5, 4, 3]


def test_over_4_the_rent_is_the_one_each_booking_kept(till, dish, shown):
    till.booked({dish: 2})
    changes = {"rent": Decimal("300.00"), "name": "Big dish"}
    edit_item(till.business, dish.pk, till.person, changes=changes)
    till.booked({dish: 1})

    [one] = shown().month.items

    # One item, under the name it has now (BOOK-7, STOCK-24).
    assert (one.item.name, one.events, one.rent) == ("Big dish", 2, Decimal(800))


def test_over_4_an_item_taken_off_a_booking_earns_nothing_on_it(till, dish, tray, shown):
    booking = till.booked({dish: 2, tray: 1})
    till.change(booking, pieces={tray.pk: Edit(1, 0)})

    assert [one.item for one in shown().month.items] == [dish]


def test_over_5_the_rent_of_the_last_six_months_this_one_first(till, dish, shown):
    till.booked({dish: 4})
    till.back({dish: 1}, day=0, now=at(-5))
    # July is in, June is not.
    till.back({dish: 2}, first_day=date(2026, 7, 1), now=at(-160))
    till.back({dish: 9}, first_day=date(2026, 6, 30), now=at(-170))

    months = shown().months

    assert [(one.first, one.rent, one.width) for one in months] == [
        (DECEMBER, 1000, 100),
        (NOVEMBER, 250, 25),
        (date(2026, 10, 1), 0, 0),
        (date(2026, 9, 1), 0, 0),
        (date(2026, 8, 1), 0, 0),
        (date(2026, 7, 1), 500, 50),
    ]
    # They stay, whatever month is shown above them.
    assert shown(date(2026, 3, 1)).months == months


def test_over_5_a_small_rent_beside_a_big_one_still_has_a_bar(till, dish, tray, shown):
    till.booked({dish: 100})
    till.back({tray: 1}, day=0, now=at(-5))

    assert [one.width for one in shown().months[:2]] == [100, 1]


def test_over_6_estimates_and_cancelled_bookings_count_in_nothing(till, dish, shown):
    till.make({dish: 95})
    till.cancel(till.booked({dish: 3}))
    # An estimate whose date has passed, and pieces that are short for an estimate alone.
    till.make({dish: 2}, day=8, now=at(1))
    till.lose(dish, 50)

    overview = shown()

    assert overview.needs == []
    assert (overview.month.rent, overview.month.items, overview.to_collect) == (0, [], 0)
    assert set(rent_by_month(overview).values()) == {0}


# ---------------------------------------------------------------------------
# The same figures as everywhere


def test_over_7_the_rent_is_the_sum_of_the_list_of_bookings(till, dish, tray, shown):
    till.booked({dish: 3, tray: 7}, day=20)
    till.back({dish: 2}, day=0, now=at(-5))
    billed(till, {tray: 11}, day=-3, discount="10")
    till.make({dish: 1})

    listed = {}
    for show in (Status.BOOKED, Status.BACK, Status.BILLED):
        for month in booking_list(*till.place, now=NOW, show=show).months:
            listed[month.first] = listed.get(month.first, 0) + sum(row.rent for row in month.rows)

    rents = rent_by_month(shown())
    assert {month: rent for month, rent in rents.items() if rent} == listed
    for month in listed:
        of_it = shown(month).month
        assert of_it.rent == listed[month] == sum(one.rent for one in of_it.items)


def test_over_7_the_money_is_that_of_the_bookings_own_pages(till, dish, shown):
    bookings = [
        billed(till, {dish: 10}, day=-20, discount="99.50"),
        billed(till, {dish: 3}, day=5),
        till.booked({dish: 1}),
    ]
    for booking, amount in zip(bookings, ("500.25", "750", "80"), strict=True):
        till.pay(booking, cash(amount))

    overview = shown()

    assert overview.month.received == sum(till.money(one).so_far.paid for one in bookings)
    # The third has no bill yet, so its rent is not to collect.
    pages = [till.money(one).so_far for one in bookings]
    assert overview.to_collect == sum(page.to_pay for page in pages if page.is_billed)
    assert overview.to_collect == Decimal("1900.25")


def test_over_7_accounts_and_all_payments_say_the_same_money(client, till, dish, shown):
    called_off = till.booked({dish: 1})
    till.pay(called_off, cash("700.50"), day=11)
    till.cancel(called_off)
    till.money_back(called_off, cash(100))
    too_much, paid, owes = (billed(till, {dish: 4}, day=day) for day in (2, 3, 4))
    till.pay(paid, cash(1000))
    till.pay(owes, cash("0.25"))
    # Paid while a bill was there, which was then made again for less.
    till.pay(too_much, cash(1000))
    till.cancel_bill(till.the_bill(too_much))
    till.bill(too_much, discount="100")

    overview, accounts = shown(), accounts_page(*till.place, now=NOW)

    waiting = [(one.booking, one.amount) for one in needs(overview)[What.GIVE_BACK]]
    assert waiting == [(one.booking, one.amount) for one in accounts.to_give_back]
    assert waiting == [(too_much, 100), (called_off, Decimal("600.50"))]
    assert overview.to_collect == accounts.to_collect == Decimal("999.75")

    client.force_login(MembershipFactory(branch=till.branch, role=Role.OWNER).user)
    page = client.get(reverse("bills:payments"), {"month": "2026-12"})
    assert page.context["came_in"] == overview.month.received == Decimal("2600.75")


def test_each_branch_and_each_business_sees_only_its_own(till, dish, shown):
    other_branch = Till(branch=BranchFactory(business=till.business))
    for other in (other_branch, Till()):
        item = other.item(100, rent=Decimal(1), purchase_price=None)
        other.booked({item: 5})
        other.out({item: 5}, at(8, 10), at(10, 10))
        owes = billed(other, {item: 5}, day=-20)
        other.pay(owes, cash("1"))
        called_off = other.booked({item: 5})
        other.pay(called_off, cash("1"))
        other.cancel(called_off)
        assert received_between(*other.place, on(1), on(31)) == 2

    overview = shown()

    # An item belongs to the whole business, so the one of the other branch is here too.
    assert [need.what for need in overview.needs] == [What.NO_PRICE]
    assert len(needs(overview)[What.NO_PRICE]) == 1
    month = overview.month
    assert (month.rent, month.received, month.items, overview.to_collect) == (0, 0, [], 0)
