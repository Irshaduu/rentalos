"""A longer list never means more queries (CONTRIBUTING.md, Tests).

A page that asks the database once for each row gets slower with every row, and nobody sees it
until a business has thousands of them. So each page that shows rows is opened with a few rows and
with many, and must make the same number of queries.

Like the permission matrix, this test finds every page by itself, so a new page must say here
whether it shows rows.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth.decorators import login_not_required
from django.db import connection
from django.http import HttpResponse
from django.test.utils import CaptureQueriesContext
from django.urls import path, reverse
from django.utils import timezone
from test_permissions import (
    MATRIX,
    OWNER,
    PAGES,
    address_of,
    bill_in,
    cancelled_bill_in,
    money_that_waits_in,
)

from apps.bills.models import WhyBillCancelled, WhyCorrected
from apps.bills.tests.factories import FinalBillFactory, FinalBillLineFactory, PaymentFactory
from apps.bookings.models import Status
from apps.bookings.tests.factories import (
    BookingChangeFactory,
    BookingFactory,
    BookingLineFactory,
    BorrowedItemFactory,
    FollowUpFactory,
    StatusChangeFactory,
)
from apps.businesses.models import Branch
from apps.businesses.tests.factories import BranchFactory
from apps.customers.tests.factories import CustomerFactory
from apps.godown.models import GoneKind
from apps.godown.tests.factories import (
    BorrowedPriceFactory,
    GivenBackFactory,
    GonePiecesFactory,
    GoneStepFactory,
    OutFactory,
    ReturnCheckFactory,
    ReturnLineFactory,
    SheetPrintFactory,
)
from apps.stock.tests.factories import (
    CountChangeFactory,
    ItemFactory,
    ItemPhotoFactory,
    PriceChangeFactory,
)
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory, UserFactory

FEW, MANY = 2, 12

#: No page asks the database more often than this. A booking's page asked most when it was set, 29
#: times (2026-12-25). Each query is a trip to the database, so one that passes this joins some of
#: them, or raises the limit and says why in its pull request.
MOST_QUERIES = 40

#: A day that has not passed when these tests run.
NEXT_YEAR = timezone.localdate() + timedelta(days=365)

#: Pages that show no rows.
NO_ROWS = {
    "users:sign_in",
    "users:sign_in_code",
    "users:sign_out",
    "users:new",
    "users:user",
    "users:edit",
    "users:code",
    "users:turn_off",
    "users:turn_on",
    # Only the newest save of the details counts.
    "users:business_details",
    "users:logo",
    # The categories of a form are fixed (STOCK-4).
    "stock:new_item",
    "stock:edit_item",
    "stock:count",
    "stock:small_photo",
    "stock:big_photo",
    # One booking has one follow-up, one reason, one venue and one time back.
    "bookings:follow_up",
    "bookings:cancel",
    "bookings:map_link",
    "home:map_link",
    "bookings:time_back",
    "bookings:new_customer",
    "bookings:edit_customer",
    # A print that was made says what it held, so it has no other row to show. It is made from the
    # selector of its page.
    "godown:sheet_file",
    # It says how many pieces left, and names none.
    "godown:undo_out",
    # One booking, and one payment of it.
    "bills:add_payment",
    "bills:correct_payment",
    "bills:correct_taken",
    # One bill, by its number.
    "bills:cancel_final_bill",
    # Each is about one line, or one borrowed item.
    "godown:came_back",
    "godown:undo_came_back",
    "godown:found",
    "godown:give_back",
    "godown:undo_give_back",
    "godown:borrowed_price",
}


def people_rows(member):
    """The Users screen: one more person, each with their own user."""

    def add_row():
        MembershipFactory(business=member.business)
        MembershipFactory(business=member.business, is_active=False)

    return reverse("users:users"), add_row


def items(member):
    """The Stock list: one more category, with an item, its count and its photo."""

    def add_row():
        change = CountChangeFactory(branch=member.branch)
        ItemPhotoFactory(business=member.business, item=change.item)

    return reverse("stock:stock"), add_row


def changes_of_an_item(member):
    """An item's box: one more change of its count and of its price, each by another person, and one
    more booking that has its pieces."""
    item = ItemFactory(business=member.business)

    def add_row():
        booking = BookingFactory(
            branch=member.branch, status=Status.BOOKED, first_day=timezone.localdate()
        )
        BookingLineFactory(branch=member.branch, booking=booking, item=item)
        CountChangeFactory(branch=member.branch, item=item)
        PriceChangeFactory(business=member.business, item=item)

    return reverse("stock:item", args=[item.pk]), add_row


def coming_events(member):
    """Home: one more event tomorrow, which waits for a late load of its own, and one after it that
    takes its pieces next."""
    now = timezone.now()

    def add_row():
        late = event_on(member, now - timedelta(days=4), Status.OUT)
        first = event_on(member, now + timedelta(days=1), Status.BOOKED)
        second = event_on(member, now + timedelta(days=3), Status.BOOKED)
        late_line = BookingLineFactory(branch=member.branch, booking=late, pieces_out=12)
        shared = BookingLineFactory(branch=member.branch, booking=first)
        CountChangeFactory(branch=member.branch, item=shared.item, pieces=shared.pieces)
        CountChangeFactory(branch=member.branch, item=late_line.item, pieces=late_line.pieces)
        BookingLineFactory(branch=member.branch, booking=first, item=late_line.item)
        BookingLineFactory(branch=member.branch, booking=second, item=shared.item)

    return reverse("home:home"), add_row


def event_on(member, loading_at, status):
    """An event with a trip of one day, on the day that its load comes back."""
    booking = BookingFactory(
        branch=member.branch,
        status=status,
        loading_at=loading_at,
        setup_at=loading_at + timedelta(hours=2),
        back_at=loading_at + timedelta(days=1),
        first_day=timezone.localdate(loading_at) + timedelta(days=1),
    )
    if status == Status.OUT:
        # The row that says when it left. Availability counts from it (AVAIL-5).
        StatusChangeFactory(
            branch=member.branch, booking=booking, status=status, made_at=loading_at
        )
    return booking


def events_of_a_day(member):
    """The box of today: one more event."""

    def add_row():
        BookingFactory(branch=member.branch, status=Status.BOOKED, first_day=timezone.localdate())

    return reverse("home:day"), add_row


def late_loads_of_a_day(member):
    """The box of a past day: one more load that was due back then, and one that nobody marked
    Out."""
    due = timezone.now() - timedelta(days=3)

    def add_row():
        event_on(member, due - timedelta(days=1), Status.OUT)
        event_on(member, due, Status.BOOKED)

    return f"{reverse('home:day')}?day={timezone.localdate(due).isoformat()}", add_row


def billed_events_of_a_day(member):
    """The box of a day: one more event, with its balance."""
    today = timezone.localdate()
    return reverse("home:day"), lambda: add_a_billed_booking(member, first_day=today)


def lines_of_an_event(member):
    """The box of an event: the rows of a booking's page."""
    address, add_row = lines_of_a_booking(member)
    key = address.rstrip("/").rpartition("/")[2]
    return reverse("home:event", args=[key]), add_row


def what_needs_the_owner(member):
    """The Overview: one more of everything that can need the Owner, and one more item that earns
    in this month."""
    now = timezone.now()

    def add_row():
        event_on(member, now - timedelta(days=3), Status.OUT)
        counted = event_on(member, now - timedelta(days=2), Status.BACK)
        StatusChangeFactory(branch=member.branch, booking=counted, status=Status.BACK, made_at=now)
        add_a_billed_booking(member, first_day=timezone.localdate() - timedelta(days=30))
        add_money_to_give_back(member)
        # Nobody owns these pieces, so it is short.
        short = event_on(member, now + timedelta(days=1), Status.BOOKED)
        item = ItemFactory(business=member.business, purchase_price=None)
        ItemPhotoFactory(business=member.business, item=item)
        BookingLineFactory(branch=member.branch, booking=short, item=item)
        BookingLineFactory(branch=member.branch, booking=counted, item=item)

    return reverse("home:overview"), add_row


def items_on_a_day(member):
    """Availability: one more item with its photo, more of it booked today than there is."""

    def add_row():
        today = timezone.localdate()
        booking = BookingFactory(branch=member.branch, status=Status.BOOKED, first_day=today)
        line = BookingLineFactory(branch=member.branch, booking=booking)
        ItemPhotoFactory(business=member.business, item=line.item)

    return reverse("home:availability"), add_row


def customers(member):
    """The customers: one more, with a booking."""

    def add_row():
        customer = CustomerFactory(business=member.business)
        BookingFactory(branch=member.branch, customer=customer)

    return reverse("bookings:customers"), add_row


def bookings(member):
    """The bookings: one more, with a line and a borrowed item, and one more call that is due."""

    def add_row():
        booking = BookingFactory(branch=member.branch)
        BookingLineFactory(branch=member.branch, booking=booking)
        BorrowedItemFactory(branch=member.branch, booking=booking)
        FollowUpFactory(branch=member.branch, booking=booking, call_on=timezone.localdate())

    return reverse("bookings:bookings"), add_row


def add_what_came_back(booking, count):
    """One more line of a count, with a missing piece that came back later and one that did not, a
    broken one, and a borrowed item with some pieces given back. Each by another person."""
    place = {"branch": booking.branch}
    line = BookingLineFactory(**place, booking=booking, pieces_out=12)
    ItemPhotoFactory(business=booking.business, item=line.item)
    ReturnLineFactory(**place, count=count, line=line)
    missing = GonePiecesFactory(**place, count=count, line=line)
    GoneStepFactory(**place, gone=missing)
    GonePiecesFactory(**place, count=count, line=line, kind=GoneKind.BROKEN)
    borrowed = BorrowedItemFactory(**place, booking=booking, pieces=3, pieces_out=3)
    about = {"line": None, "borrowed": borrowed}
    ReturnLineFactory(**place, count=count, **about, sent=3, back=3, broken=0)
    GonePiecesFactory(**place, count=count, **about, kind=GoneKind.BROKEN, price=None)
    GivenBackFactory(**place, borrowed=borrowed)


def what_came_back(member):
    """The page of a booking that is Back: what is missing and broken, and what is borrowed."""
    count = ReturnCheckFactory(branch=member.branch)

    def add_row():
        add_what_came_back(count.booking, count)

    return reverse("bookings:booking", args=[count.booking.pk]), add_row


def lines_to_bill(member):
    """The final bill before it is made: one more line, with what is gone of it and what was
    borrowed, and one more bill that was cancelled."""
    count = ReturnCheckFactory(branch=member.branch)
    booking = count.booking

    def add_row():
        add_what_came_back(booking, count)
        FinalBillFactory(
            branch=member.branch,
            booking=booking,
            cancelled_at=timezone.now(),
            cancelled_by=UserFactory(),
            cancelled_why=WhyBillCancelled.AMOUNT,
        )

    return reverse("bills:final_bill", args=[booking.pk]), add_row


def lines_by_the_address_that_makes_it(member):
    """The same page, opened by the address that makes the bill."""
    address, add_row = lines_to_bill(member)
    return f"{address}{uuid.uuid7()}/make/", add_row


def add_to_the_bill(bill):
    """One more line of a saved bill, and one more payment."""
    FinalBillLineFactory(branch=bill.branch, bill=bill)
    PaymentFactory(branch=bill.branch, booking=bill.booking)


def lines_that_were_billed(member):
    """The final bill once it is made, with its paper."""
    bill = bill_in(member.business)
    return reverse("bills:final_bill", args=[bill.booking.pk]), lambda: add_to_the_bill(bill)


def lines_in_the_file_of_a_bill(member):
    bill = bill_in(member.business)
    return reverse("bills:bill_file", args=[bill.pk]), lambda: add_to_the_bill(bill)


def lines_of_a_cancelled_bill(member):
    bill = cancelled_bill_in(member.business)
    return reverse("bills:cancelled_bill", args=[bill.pk]), lambda: add_to_the_bill(bill)


def bookings_that_take_money(member):
    """The box for money that waits: one more booking of the same customer to move it to."""
    booking = money_that_waits_in(member.business)

    def add_row():
        add_a_billed_booking(member, customer=booking.customer)
        BookingFactory(branch=member.branch, customer=booking.customer, first_day=NEXT_YEAR)

    address = reverse("bills:money_to_give_back", args=[booking.pk, uuid.uuid7()])
    return address, add_row


def money_work(member):
    """Accounts: one more row in each of its cards, each with a customer of its own."""

    def add_row():
        place = {"branch": member.branch}
        add_money_to_give_back(member)
        counted = BookingFactory(**place, status=Status.BACK)
        BookingLineFactory(**place, booking=counted)
        add_a_billed_booking(member)

    return reverse("bills:accounts"), add_row


def add_money_to_give_back(member):
    """One cancelled booking with a payment on it, and one that was paid above its bill."""
    place = {"branch": member.branch}
    cancelled = BookingFactory(**place, status=Status.CANCELLED)
    PaymentFactory(**place, booking=cancelled)
    paid_too_much = FinalBillFactory(**place)
    FinalBillLineFactory(**place, bill=paid_too_much)
    PaymentFactory(**place, booking=paid_too_much.booking, amount=Decimal(3000))


def payments_of_this_month(member):
    """One more payment, on a booking of its own."""

    def add_row():
        booking = BookingFactory(branch=member.branch)
        PaymentFactory(branch=member.branch, booking=booking)

    return reverse("bills:payments"), add_row


def payments_in_the_file(member):
    _page, add_row = payments_of_this_month(member)
    return reverse("bills:payments_file"), add_row


def add_a_billed_booking(member, **more):
    booking = BookingFactory(branch=member.branch, status=Status.BILLED, **more)
    BookingLineFactory(branch=member.branch, booking=booking)
    add_to_the_bill(FinalBillFactory(branch=member.branch, booking=booking))


def billed_bookings(member):
    """The bookings that are billed: one more, with its balance."""
    return f"{reverse('bookings:bookings')}?show=billed", lambda: add_a_billed_booking(member)


def billed_bookings_of_a_customer(member):
    customer = CustomerFactory(business=member.business)
    address = reverse("bookings:customer", args=[customer.pk])
    return address, lambda: add_a_billed_booking(member, customer=customer)


def lines_of_a_booking(member):
    """A booking's page: one more item, a borrowed one, another booking that takes the same item
    next, a change by another person, and a payment and a corrected one, each by others."""
    booking = BookingFactory(branch=member.branch, status=Status.BOOKED)

    def add_row():
        line = BookingLineFactory(branch=member.branch, booking=booking)
        ItemPhotoFactory(business=member.business, item=line.item)
        CountChangeFactory(branch=member.branch, item=line.item, pieces=line.pieces)
        BorrowedItemFactory(branch=member.branch, booking=booking)
        after = {
            "loading_at": booking.back_at + timedelta(hours=2),
            "setup_at": booking.back_at + timedelta(hours=4),
            "back_at": booking.back_at + timedelta(days=2),
        }
        next_one = BookingFactory(
            branch=member.branch,
            status=Status.BOOKED,
            first_day=timezone.localdate(booking.back_at) + timedelta(days=1),
            **after,
        )
        BookingLineFactory(branch=member.branch, booking=next_one, item=line.item)
        BookingChangeFactory(branch=member.branch, booking=booking)
        PaymentFactory(branch=member.branch, booking=booking)
        corrected = {"corrected_at": timezone.now(), "corrected_why": WhyCorrected.TYPED_TWICE}
        PaymentFactory(
            branch=member.branch,
            booking=booking,
            corrected_by=UserFactory(),
            corrected_key=uuid.uuid7(),
            **corrected,
        )

    return reverse("bookings:booking", args=[booking.pk]), add_row


def boxes_of_a_booking(member):
    """The form of a booking: one more item with what holds it, and one more borrowed item."""
    address, add_row = lines_of_a_booking(member)
    return f"{address}edit/", add_row


def lines_of_an_estimate(member):
    """The estimate's paper: one more item, in a category of its own, and a borrowed one."""
    booking = BookingFactory(branch=member.branch)

    def add_row():
        BookingLineFactory(branch=member.branch, booking=booking)
        BorrowedItemFactory(branch=member.branch, booking=booking)

    return reverse("bookings:estimate_paper", args=[booking.pk]), add_row


def lines_in_its_file(member):
    """The same paper as a file."""
    address, add_row = lines_of_an_estimate(member)
    return f"{address}pdf/", add_row


def a_copy_of_a_booking(member):
    """A new estimate that opens with the rows of an earlier one."""
    address, add_row = lines_of_a_booking(member)
    earlier = address.rstrip("/").rpartition("/")[2]
    new_address = reverse("bookings:new_estimate", args=[uuid.uuid7()])
    return f"{new_address}?copy={earlier}", add_row


def the_same_booking(member):
    """The same page, opened by the address that makes an estimate a booking."""
    address, add_row = lines_of_a_booking(member)
    return f"{address}book/", add_row


def bookings_of_a_customer(member):
    customer = CustomerFactory(business=member.business)

    def add_row():
        booking = BookingFactory(branch=member.branch, customer=customer)
        BookingLineFactory(branch=member.branch, booking=booking)

    return reverse("bookings:customer", args=[customer.pk]), add_row


def customers_with_nearly_one_name(member):
    """The box to put two customers together: a few more to pick from, and then how many more."""
    customer = CustomerFactory(business=member.business, name="Pearl")

    def add_row():
        CustomerFactory(business=member.business, name="Pearl")

    return reverse("bookings:put_together", args=[customer.pk]), add_row


def loads(member):
    """The timetable: one more load to go today, one that is late, one out with a second trip
    that waits, and one that is counted, with what is gone and what was borrowed."""
    now = timezone.now()

    def add_row():
        for status, days in ((Status.BOOKED, 0), (Status.BOOKED, -2), (Status.OUT, -4)):
            day = now + timedelta(days=days)
            booking = BookingFactory(
                branch=member.branch,
                status=status,
                first_day=timezone.localdate(day),
                loading_at=day,
                setup_at=day + timedelta(hours=1),
                back_at=day + timedelta(days=1),
            )
            if status == Status.BOOKED:
                SheetPrintFactory(branch=member.branch, booking=booking)
            left = {"pieces": 12, "pieces_out": 5 if status == Status.OUT else 0}
            BookingLineFactory(branch=member.branch, booking=booking, **left)
            BorrowedItemFactory(branch=member.branch, booking=booking)
            if status == Status.OUT:
                # The row that says when it left. Availability counts from it (AVAIL-5).
                StatusChangeFactory(
                    branch=member.branch, booking=booking, status=status, made_at=day
                )
        count = ReturnCheckFactory(branch=member.branch)
        add_what_came_back(count.booking, count)

    return reverse("godown:godown"), add_row


def lines_to_load(member):
    """The box Mark Out: one more item, and a borrowed one."""
    booking = BookingFactory(branch=member.branch, status=Status.BOOKED)

    def add_row():
        line = BookingLineFactory(branch=member.branch, booking=booking)
        ItemPhotoFactory(business=member.business, item=line.item)
        BorrowedItemFactory(branch=member.branch, booking=booking)

    return reverse("godown:mark_out", args=[booking.pk]), add_row


def lines_to_load_over_home(member):
    """The same box, opened from the box of an event."""
    address, add_row = lines_to_load(member)
    key = address.split("/")[-3]
    return reverse("home:mark_out", args=[key]), add_row


def lines_of_a_sheet(member):
    """The Loading Sheet, printed once and changed since: one more item, and a borrowed one."""
    booking = BookingFactory(branch=member.branch, status=Status.BOOKED)
    SheetPrintFactory(branch=member.branch, booking=booking)

    def add_row():
        BookingLineFactory(branch=member.branch, booking=booking)
        BorrowedItemFactory(branch=member.branch, booking=booking)

    return reverse("godown:loading_sheet", args=[booking.pk]), add_row


def the_same_sheet(member):
    """The same page, opened by the address that keeps a print."""
    address, add_row = lines_of_a_sheet(member)
    return f"{address}{uuid.uuid7()}/print/", add_row


def lines_that_left(member):
    """The delivery list: one more item, and a borrowed one."""
    booking = BookingFactory(branch=member.branch, status=Status.OUT)
    OutFactory(branch=member.branch, booking=booking)
    # The row that says when it left, as in loads().
    StatusChangeFactory(branch=member.branch, booking=booking, status=Status.OUT)

    def add_row():
        BookingLineFactory(branch=member.branch, booking=booking, pieces_out=12)
        BorrowedItemFactory(branch=member.branch, booking=booking, pieces_out=1)

    return reverse("godown:delivery_list", args=[booking.pk]), add_row


def that_list_as_a_file(member):
    address, add_row = lines_that_left(member)
    return f"{address}file/", add_row


def lines_to_count(member):
    """The return check: one more item that is out, and a borrowed one."""
    booking = BookingFactory(branch=member.branch, status=Status.OUT)
    # The row that says when it left, as in loads().
    StatusChangeFactory(branch=member.branch, booking=booking, status=Status.OUT)

    def add_row():
        line = BookingLineFactory(branch=member.branch, booking=booking, pieces_out=12)
        ItemPhotoFactory(business=member.business, item=line.item)
        BorrowedItemFactory(branch=member.branch, booking=booking, pieces_out=1)

    return reverse("godown:return_check", args=[booking.pk]), add_row


def lines_that_are_gone(member):
    """The Missing & Damage bill: one more item with a missing and a broken piece, and a borrowed
    one, each with its price."""
    count = ReturnCheckFactory(branch=member.branch)
    place = {"branch": member.branch}

    def add_row():
        line = BookingLineFactory(**place, booking=count.booking, pieces_out=12)
        GonePiecesFactory(**place, count=count, line=line)
        GonePiecesFactory(**place, count=count, line=line, kind=GoneKind.BROKEN)
        borrowed = BorrowedItemFactory(**place, booking=count.booking, pieces_out=1)
        GonePiecesFactory(**place, count=count, line=None, borrowed=borrowed, price=None)
        BorrowedPriceFactory(**place, borrowed=borrowed)

    return reverse("godown:damage_bill", args=[count.booking.pk]), add_row


def that_bill_as_a_file(member):
    address, add_row = lines_that_are_gone(member)
    return f"{address}pdf/", add_row


def lines_with_a_key(member):
    """The same page, opened by the address its count is sent to."""
    address, add_row = lines_to_count(member)
    return f"{address}{uuid.uuid7()}/", add_row


def changes_under_its_photo(member):
    """The same box, opened by the address its photo is sent to."""
    address, add_row = changes_of_an_item(member)
    return f"{address}photo/", add_row


#: Pages that show rows: from a signed-in Owner, who sees the most, to the page's address and a
#: function that adds one row. Each row brings links of its own, or a missing select_related()
#: would stay hidden.
WITH_ROWS = {
    "users:users": people_rows,
    "stock:stock": items,
    "stock:item": changes_of_an_item,
    "stock:set_photo": changes_under_its_photo,
    "bookings:bookings": bookings,
    "bookings:booking": lines_of_a_booking,
    "bookings:book": the_same_booking,
    "bookings:edit": boxes_of_a_booking,
    "bookings:estimate_paper": lines_of_an_estimate,
    "bookings:estimate_file": lines_in_its_file,
    "bookings:new_estimate": a_copy_of_a_booking,
    "bookings:customers": customers,
    "bookings:customer": bookings_of_a_customer,
    "bookings:put_together": customers_with_nearly_one_name,
    "godown:godown": loads,
    "godown:loading_sheet": lines_of_a_sheet,
    "godown:print_sheet": the_same_sheet,
    "godown:delivery_list": lines_that_left,
    "godown:delivery_file": that_list_as_a_file,
    "godown:mark_out": lines_to_load,
    "home:home": coming_events,
    "home:day": events_of_a_day,
    "home:event": lines_of_an_event,
    "home:mark_out": lines_to_load_over_home,
    "home:availability": items_on_a_day,
    "home:overview": what_needs_the_owner,
    "godown:return_check": lines_to_count,
    "godown:save_count": lines_with_a_key,
    "godown:damage_bill": lines_that_are_gone,
    "godown:damage_file": that_bill_as_a_file,
    "bills:accounts": money_work,
    "bills:payments": payments_of_this_month,
    "bills:payments_file": payments_in_the_file,
    "bills:money_to_give_back": bookings_that_take_money,
    "bills:final_bill": lines_to_bill,
    "bills:make_final_bill": lines_by_the_address_that_makes_it,
    "bills:cancelled_bill": lines_of_a_cancelled_bill,
    "bills:bill_file": lines_in_the_file_of_a_bill,
}

#: Pages that show other rows in another state, by a name of their own.
IN_ANOTHER_STATE = {
    "bookings:booking that is Back": what_came_back,
    "home:day that has passed": late_loads_of_a_day,
    "bookings:bookings that are Billed": billed_bookings,
    "bookings:customer with bills": billed_bookings_of_a_customer,
    "home:day with bills": billed_events_of_a_day,
    "bills:final_bill that is made": lines_that_were_billed,
}


def queries_of(client, address):
    """The SQL of one visit to this page, and the page."""
    with CaptureQueriesContext(connection) as queries:
        response = client.get(address)
    assert response.status_code == 200, f"{address} answered {response.status_code}."
    return [query["sql"] for query in queries.captured_queries], response.content


def assert_same_queries(client, address, add_row):
    """The page makes the same number of queries with a few rows and with many."""
    for _ in range(FEW):
        add_row()
    # The first visit writes down that the person is here, which the next ones do not.
    client.get(address)
    few, few_page = queries_of(client, address)
    for _ in range(MANY - FEW):
        add_row()
    many, many_page = queries_of(client, address)

    # So a row added where the page never looks cannot pass for a good page.
    assert len(many_page) > len(few_page), f"The new rows never reached {address}."
    assert len(many) == len(few), (
        f"{address} made {len(few)} queries with {FEW} rows and {len(many)} with {MANY}:\n"
        + "\n".join(many)
    )
    assert_not_too_many(address, many)


def assert_not_too_many(address, queries):
    assert len(queries) <= MOST_QUERIES, f"{address} made {len(queries)} queries:\n" + "\n".join(
        queries
    )


def test_every_page_says_whether_it_shows_rows():
    assert NO_ROWS | WITH_ROWS.keys() == PAGES.keys()
    assert not NO_ROWS & WITH_ROWS.keys()


@pytest.mark.django_db
@pytest.mark.parametrize("name", sorted(WITH_ROWS | IN_ANOTHER_STATE))
def test_a_longer_list_means_no_more_queries(client, name):
    member = MembershipFactory(owner=True)
    client.force_login(member.user)

    address, add_row = (WITH_ROWS | IN_ANOTHER_STATE)[name](member)

    assert_same_queries(client, address, add_row)


@pytest.mark.django_db
@pytest.mark.parametrize("name", sorted(name for name in NO_ROWS if MATRIX[name][OWNER] == 200))
def test_a_page_with_no_rows_stays_under_the_limit_too(client, name):
    member = MembershipFactory(owner=True)
    client.force_login(member.user)
    address = address_of(name, member.business)
    # The first visit writes down that the person is here, which the next ones do not.
    client.get(address)

    assert_not_too_many(address, queries_of(client, address)[0])


@pytest.mark.django_db
def test_more_loads_mean_no_more_queries_on_the_godown_managers_home(client):
    """Their calendar and their day count loads, which the Owner's do not (HOME-3)."""
    member = MembershipFactory(role=Role.GODOWN_MANAGER)
    client.force_login(member.user)

    for rows in (coming_events, late_loads_of_a_day):
        assert_same_queries(client, *rows(member))


# ---------------------------------------------------------------------------
# Planted pages prove that the check catches what it must. They are public: they show nothing
# private.


@login_not_required
def one_query_for_all_rows(request):
    return HttpResponse(", ".join(branch.name for branch in Branch.objects.order_by("name")))


@login_not_required
def one_query_for_each_row(request):
    keys = Branch.objects.values_list("pk", flat=True)
    return HttpResponse(", ".join(Branch.objects.get(pk=key).name for key in keys))


@login_not_required
def rows_never_shown(request):
    return HttpResponse("No rows here.")


urlpatterns = [
    path("good/", one_query_for_all_rows),
    path("bad/", one_query_for_each_row),
    path("empty/", rows_never_shown),
]


@pytest.mark.django_db
@pytest.mark.urls(__name__)
def test_a_page_with_one_query_for_all_rows_passes(client):
    assert_same_queries(client, "/good/", BranchFactory)


@pytest.mark.django_db
@pytest.mark.urls(__name__)
@pytest.mark.parametrize(
    ("address", "problem"),
    [
        ("/bad/", "made 3 queries with 2 rows and 13 with 12"),
        ("/empty/", "never reached"),
        ("/no-such-page/", "answered 404"),
    ],
)
def test_a_page_that_hides_its_cost_is_caught(client, address, problem):
    with pytest.raises(AssertionError, match=problem):
        assert_same_queries(client, address, BranchFactory)
