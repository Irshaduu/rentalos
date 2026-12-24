"""The permission matrix: every page, for every kind of visitor (ADR-0020, ROLE-11).

It finds every page by itself, from the project's own list of addresses, so a new page
with no row fails here. Each answer is typed by hand, never read from the permission
lists: this test is the second opinion on them.
"""

import uuid
from urllib.parse import urlsplit

import pytest
from django import forms
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver, include, path, reverse
from django.utils import timezone

from apps.bills.models import Kind, WhyBillCancelled
from apps.bills.tests.factories import FinalBillFactory, FinalBillLineFactory, PaymentFactory
from apps.bookings.models import Status
from apps.bookings.tests.factories import (
    BookingFactory,
    BookingLineFactory,
    BorrowedItemFactory,
)
from apps.businesses.models import Branch
from apps.businesses.tests.factories import BranchFactory, BusinessFactory
from apps.customers.tests.factories import CustomerFactory
from apps.godown.models import Step
from apps.godown.services import print_sheet
from apps.godown.tests.factories import (
    GivenBackFactory,
    GonePiecesFactory,
    GoneStepFactory,
    OutFactory,
    ReturnLineFactory,
)
from apps.stock.tests.factories import ItemFactory, ItemPhotoFactory
from apps.users.decorators import page
from apps.users.models import Role
from apps.users.roles import PERMISSIONS
from apps.users.services import turn_off
from apps.users.tests.factories import (
    BusinessDetailsFactory,
    DeveloperFactory,
    MembershipFactory,
    UserFactory,
)

#: Addresses that are not pages of the app, and why.
NOT_PAGES = {
    "admin": "the Django admin: only for the developer, with its own checks",
    "health": "the host's health check: public, and it shows nothing",
}

SIGNED_OUT, TURNED_OFF = "signed out", "turned off"
OWNER, ACCOUNTANT, OFFICE, GODOWN = "owner", "accountant", "office_staff", "godown_manager"
DEVELOPER, SUPERUSER = "developer", "superuser"

VISITORS = [SIGNED_OUT, OWNER, ACCOUNTANT, OFFICE, GODOWN, TURNED_OFF, DEVELOPER, SUPERUSER]

#: Where a visitor who is not signed in is sent.
SIGN_IN = "/sign-in/"
#: The two answers that let nobody in.
NO_WAY_IN = (403, SIGN_IN)


def row(*, owner, accountant, office, godown):
    """A page's answer for each visitor: a status code, or the address it sends them to.
    Nobody outside a business ever gets in: a visitor and a person who is turned off go
    to the sign-in page, and the developer is refused, a superuser too."""
    return {
        SIGNED_OUT: SIGN_IN,
        OWNER: owner,
        ACCOUNTANT: accountant,
        OFFICE: office,
        GODOWN: godown,
        TURNED_OFF: SIGN_IN,
        DEVELOPER: 403,
        SUPERUSER: 403,
    }


START, USERS = "/", "/users/"
#: Each page's row, by its address name, like "users:users". Typed by hand. A public page
#: writes its whole row, without row(). An address that only saves sends a GET to a page that
#: shows something, because a person whose session ended while they saved comes back with a GET.
MATRIX: dict[str, dict] = {
    # HOME-1: the start page of every role, with its days and its events.
    "home:home": row(owner=200, accountant=200, office=200, godown=200),
    "home:day": row(owner=200, accountant=200, office=200, godown=200),
    "home:event": row(owner=200, accountant=200, office=200, godown=200),
    # ROLE-46
    "home:map_link": row(owner=200, accountant=403, office=200, godown=200),
    # ROLE-27
    "home:mark_out": row(owner=200, accountant=403, office=403, godown=200),
    # Someone already signed in goes to the start page (SIGN-26), which then refuses the
    # developer.
    "users:sign_in": dict.fromkeys(VISITORS, START) | {SIGNED_OUT: 200, TURNED_OFF: 200},
    # Never without the email step (SIGN-13).
    "users:sign_in_code": (
        dict.fromkeys(VISITORS, START) | {SIGNED_OUT: SIGN_IN, TURNED_OFF: SIGN_IN}
    ),
    "users:sign_out": row(owner=200, accountant=200, office=200, godown=200),
    "users:users": row(owner=200, accountant=403, office=403, godown=403),
    "users:new": row(owner=200, accountant=403, office=403, godown=403),
    "users:user": row(owner=200, accountant=403, office=403, godown=403),
    "users:edit": row(owner=USERS, accountant=403, office=403, godown=403),
    "users:code": row(owner=USERS, accountant=403, office=403, godown=403),
    "users:turn_off": row(owner=200, accountant=403, office=403, godown=403),
    "users:turn_on": row(owner=USERS, accountant=403, office=403, godown=403),
    # ROLE-47. The logo stands on every paper, so no role is kept from it.
    "users:business_details": row(owner=200, accountant=403, office=403, godown=403),
    "users:logo": row(owner=200, accountant=200, office=200, godown=200),
    "stock:stock": row(owner=200, accountant=200, office=200, godown=200),
    "stock:item": row(owner=200, accountant=200, office=200, godown=200),
    "stock:new_item": row(owner=200, accountant=403, office=200, godown=200),
    # Each role gets its own boxes (ROLE-14 to ROLE-16; apps/stock/tests/test_stock_pages.py).
    "stock:edit_item": row(owner=200, accountant=200, office=200, godown=200),
    "stock:count": row(owner=200, accountant=403, office=403, godown=200),
    "stock:set_photo": row(owner=200, accountant=403, office=200, godown=200),
    "stock:small_photo": row(owner=200, accountant=200, office=200, godown=200),
    "stock:big_photo": row(owner=200, accountant=200, office=200, godown=200),
    # ROLE-44: the list. One booking opens to every role; what it shows follows ROLE-18.
    "bookings:bookings": row(owner=200, accountant=200, office=200, godown=403),
    "bookings:booking": row(owner=200, accountant=200, office=200, godown=200),
    # ROLE-20, ROLE-22 and ROLE-24.
    "bookings:new_estimate": row(owner=200, accountant=403, office=200, godown=403),
    "bookings:edit": row(owner=200, accountant=403, office=200, godown=403),
    # ROLE-25: the paper's page, and its file.
    "bookings:estimate_paper": row(owner=200, accountant=403, office=200, godown=403),
    "bookings:estimate_file": row(owner=200, accountant=403, office=200, godown=403),
    # ROLE-21, ROLE-20 and ROLE-23. Opened by its address, "book" is the booking's page.
    "bookings:book": row(owner=200, accountant=403, office=200, godown=403),
    "bookings:follow_up": row(owner=200, accountant=403, office=200, godown=403),
    "bookings:cancel": row(owner=200, accountant=403, office=200, godown=403),
    # ROLE-46
    "bookings:map_link": row(owner=200, accountant=403, office=200, godown=200),
    # ROLE-45
    "bookings:time_back": row(owner=200, accountant=403, office=200, godown=200),
    # ROLE-44 and ROLE-19.
    "bookings:customers": row(owner=200, accountant=200, office=200, godown=403),
    "bookings:customer": row(owner=200, accountant=200, office=200, godown=403),
    "bookings:new_customer": row(owner=200, accountant=403, office=200, godown=403),
    "bookings:edit_customer": row(owner=200, accountant=403, office=200, godown=403),
    "bookings:put_together": row(owner=200, accountant=403, office=200, godown=403),
    "godown:godown": row(owner=200, accountant=403, office=403, godown=200),
    # ROLE-26: each paper's page, and its file. Opened by its address, "print_sheet" is the first
    # one.
    "godown:loading_sheet": row(owner=200, accountant=403, office=403, godown=200),
    "godown:print_sheet": row(owner=200, accountant=403, office=403, godown=200),
    "godown:sheet_file": row(owner=200, accountant=403, office=403, godown=200),
    "godown:delivery_list": row(owner=200, accountant=403, office=403, godown=200),
    "godown:delivery_file": row(owner=200, accountant=403, office=403, godown=200),
    # ROLE-27
    "godown:mark_out": row(owner=200, accountant=403, office=403, godown=200),
    "godown:undo_out": row(owner=200, accountant=403, office=403, godown=200),
    # ROLE-36 and ROLE-37.
    "bills:add_payment": row(owner=200, accountant=200, office=403, godown=403),
    "bills:correct_payment": row(owner=200, accountant=200, office=403, godown=403),
    # ROLE-40, and its correction (ROLE-37).
    "bills:money_to_give_back": row(owner=200, accountant=200, office=403, godown=403),
    "bills:correct_taken": row(owner=200, accountant=200, office=403, godown=403),
    # ROLE-49: the two pages, and the file of a month.
    "bills:accounts": row(owner=200, accountant=200, office=403, godown=403),
    "bills:payments": row(owner=200, accountant=200, office=403, godown=403),
    "bills:payments_file": row(owner=200, accountant=200, office=403, godown=403),
    # ROLE-32 to ROLE-34. Opened by its address, "make_final_bill" is the bill's page.
    "bills:final_bill": row(owner=200, accountant=200, office=403, godown=403),
    "bills:make_final_bill": row(owner=200, accountant=200, office=403, godown=403),
    # ROLE-35: the page of a cancelled one, and the file of each.
    "bills:cancelled_bill": row(owner=200, accountant=200, office=403, godown=403),
    "bills:bill_file": row(owner=200, accountant=200, office=403, godown=403),
    # ROLE-42
    "bills:cancel_final_bill": row(owner=200, accountant=200, office=403, godown=403),
    # ROLE-43
    "home:availability": row(owner=200, accountant=403, office=200, godown=200),
    # ROLE-39
    "home:overview": row(owner=200, accountant=403, office=403, godown=403),
    # ROLE-28
    "godown:return_check": row(owner=200, accountant=403, office=403, godown=200),
    "godown:save_count": row(owner=200, accountant=403, office=403, godown=200),
    # ROLE-29
    "godown:came_back": row(owner=200, accountant=403, office=403, godown=200),
    "godown:undo_came_back": row(owner=200, accountant=403, office=403, godown=200),
    "godown:found": row(owner=200, accountant=403, office=403, godown=200),
    # ROLE-30
    "godown:give_back": row(owner=200, accountant=403, office=403, godown=200),
    "godown:undo_give_back": row(owner=200, accountant=403, office=403, godown=200),
    # ROLE-31: the paper's page, and its file.
    "godown:damage_bill": row(owner=200, accountant=200, office=200, godown=403),
    "godown:damage_file": row(owner=200, accountant=200, office=200, godown=403),
    # ROLE-48
    "godown:borrowed_price": row(owner=200, accountant=200, office=403, godown=403),
}

#: Addresses that answer with a picture, never with a page to read or to measure.
PHOTOS = {"stock:small_photo", "stock:big_photo"}
PICTURES = PHOTOS | {"users:logo"}
#: The same, with the papers as files, and the file for a spreadsheet.
FILES = PICTURES | {
    "bookings:estimate_file",
    "godown:sheet_file",
    "godown:delivery_file",
    "godown:damage_file",
    "bills:bill_file",
    "bills:payments_file",
}


def branch_of(business=None):
    """The branch of the people of this business, or a branch of another one."""
    if business is None:
        return BranchFactory()
    branch = Branch.objects.for_business(business).order_by("pk").first()
    return branch or BranchFactory(business=business)


def booking_in(business=None, status=Status.ESTIMATE):
    """An estimate of this business, in the branch of its people."""
    return BookingFactory(branch=branch_of(business), status=status)


def load_to_go(business=None):
    """A booking whose load has not left yet."""
    booking = booking_in(business, Status.BOOKED)
    BookingLineFactory(branch=booking.branch, booking=booking)
    return booking


def load_that_left(business=None):
    return booking_in(business, Status.OUT)


def load_with_its_out(business=None):
    """A booking whose load left, with the row that says so."""
    return out_in(business).booking


def print_in(business=None):
    """A print of a Loading Sheet that is still right."""
    booking = load_to_go(business)
    return print_sheet(booking.business, booking.branch, booking.pk, uuid.uuid7(), UserFactory())


def out_in(business=None):
    return OutFactory(branch=branch_of(business))


def payment_in(business=None):
    """A payment on such an estimate."""
    booking = booking_in(business)
    return PaymentFactory(branch=booking.branch, booking=booking)


def money_that_waits_in(business=None):
    """A cancelled booking that was paid on."""
    booking = booking_in(business, Status.CANCELLED)
    PaymentFactory(branch=booking.branch, booking=booking)
    return booking


def given_money_back_in(business=None):
    """Money that was given back from such a booking."""
    booking = money_that_waits_in(business)
    return PaymentFactory(branch=booking.branch, booking=booking, kind=Kind.GIVEN_BACK)


def missing_in(business=None):
    """A row of missing pieces of a booking that is Back."""
    return GonePiecesFactory(branch=branch_of(business))


def back_with_one_missing(business=None):
    """A booking that is Back, with missing pieces that have their price."""
    return missing_in(business).count.booking


def counted_in(business=None):
    """A booking that is Back, with a line to bill."""
    booking = booking_in(business, Status.BACK)
    BookingLineFactory(branch=booking.branch, booking=booking, pieces_out=12)
    return booking


def bill_in(business=None, **more):
    """A final bill that counts, with one line."""
    bill = FinalBillFactory(branch=branch_of(business), **more)
    FinalBillLineFactory(branch=bill.branch, bill=bill)
    return bill


def cancelled_bill_in(business=None):
    cancelled = {"cancelled_at": timezone.now(), "cancelled_why": WhyBillCancelled.AMOUNT}
    return bill_in(business, booking__status=Status.BACK, cancelled_by=UserFactory(), **cancelled)


def charged_in(business=None):
    """A row of missing pieces that a final bill charged."""
    missing = GonePiecesFactory(branch=branch_of(business), count__booking__status=Status.BILLED)
    GoneStepFactory(branch=missing.branch, gone=missing, step=Step.CHARGED, pieces=missing.pieces)
    return missing


def came_back_in(business=None):
    return GoneStepFactory(branch=branch_of(business))


def borrowed_in(business=None):
    """A borrowed item that came back whole, and is not given back yet."""
    branch = branch_of(business)
    booking = BookingFactory(branch=branch, status=Status.BACK)
    borrowed = BorrowedItemFactory(branch=branch, booking=booking, pieces=3, pieces_out=3)
    ReturnLineFactory(
        branch=branch,
        count__booking=booking,
        line=None,
        borrowed=borrowed,
        sent=3,
        back=3,
        broken=0,
    )
    return borrowed


def given_back_in(business=None):
    return GivenBackFactory(branch=branch_of(business))


#: Each page whose address holds a record's key: how to make such a record for a business.
RECORD_PAGES = (
    dict.fromkeys(
        ["users:user", "users:edit", "users:code", "users:turn_off", "users:turn_on"],
        MembershipFactory,
    )
    | dict.fromkeys(
        ["stock:item", "stock:edit_item", "stock:count", "stock:set_photo"], ItemFactory
    )
    | dict.fromkeys(PHOTOS, ItemPhotoFactory)
    | {"users:logo": BusinessDetailsFactory}
    | dict.fromkeys(
        [
            f"bookings:{page}"
            for page in (
                "booking",
                "edit",
                "estimate_paper",
                "estimate_file",
                "book",
                "follow_up",
                "cancel",
                "map_link",
            )
        ],
        booking_in,
    )
    | {
        "home:event": load_to_go,
        "home:map_link": load_to_go,
        "home:mark_out": load_to_go,
        "bookings:time_back": load_that_left,
        "godown:loading_sheet": load_to_go,
        "godown:print_sheet": load_to_go,
        "godown:sheet_file": print_in,
        "godown:delivery_list": load_with_its_out,
        "godown:delivery_file": load_with_its_out,
        "godown:mark_out": load_to_go,
        "godown:undo_out": out_in,
        "godown:return_check": load_that_left,
        "godown:save_count": load_that_left,
        "godown:came_back": missing_in,
        "godown:undo_came_back": came_back_in,
        "godown:found": charged_in,
        "godown:give_back": borrowed_in,
        "godown:undo_give_back": given_back_in,
        "godown:damage_bill": back_with_one_missing,
        "godown:damage_file": back_with_one_missing,
        "godown:borrowed_price": borrowed_in,
    }
    | dict.fromkeys(
        ["bookings:customer", "bookings:edit_customer", "bookings:put_together"], CustomerFactory
    )
    | {
        "bills:add_payment": booking_in,
        "bills:correct_payment": payment_in,
        "bills:money_to_give_back": money_that_waits_in,
        "bills:correct_taken": given_money_back_in,
        "bills:final_bill": counted_in,
        "bills:make_final_bill": counted_in,
        "bills:cancelled_bill": cancelled_bill_in,
        "bills:bill_file": bill_in,
        "bills:cancel_final_bill": bill_in,
    }
)

#: Pages whose one key is a new one, made by the page before.
NEW_KEY_PAGES = {"users:new", "stock:new_item", "bookings:new_customer", "bookings:new_estimate"}


def found_pages(resolver, prefix=""):
    """Every page under these addresses, by name, with its address and its view."""
    found = {}
    for item in resolver.url_patterns:
        if isinstance(item, URLResolver):
            if item.namespace not in NOT_PAGES:
                inside = f"{prefix}{item.namespace}:" if item.namespace else prefix
                found |= found_pages(item, inside)
        elif isinstance(item, URLPattern):
            assert item.name, f"Give every page a name: {item.pattern} has none."
            if item.name not in NOT_PAGES:
                found[f"{prefix}{item.name}"] = item
    return found


def address_of(name, business):
    """The page's address, with a key of this business's when the page has one."""
    if name in RECORD_PAGES:
        return address_with(name, RECORD_PAGES[name](business=business).pk)
    return address_with(name, uuid.uuid7()) if name in NEW_KEY_PAGES else reverse(name)


def address_with(name, key):
    """The page's address with this key. A second key in it is a new one."""
    keys = {"key": key, "new_key": uuid.uuid7()}
    return reverse(name, kwargs={part: keys[part] for part in PAGES[name].pattern.converters})


def mark_problem(view):
    """What is wrong with a page's mark, or None when it is right."""
    if not getattr(view, "login_required", True):
        return None
    mark = getattr(view, "page_mark", None)
    if mark is None:
        return "it has no @page mark"
    if not mark.every_member and mark.permission not in PERMISSIONS:
        return f"no app lists the permission {mark.permission!r}"
    return None


def sign_in_as(client, visitor):
    """Signs this browser in as this kind of visitor. Answers with their business, or with some
    business for a visitor who has none, so only the role decides what a page answers."""
    if visitor == SIGNED_OUT:
        return BusinessFactory()
    if visitor in (DEVELOPER, SUPERUSER):
        client.force_login(DeveloperFactory(is_superuser=visitor == SUPERUSER))
        return BusinessFactory()
    if visitor == TURNED_OFF:
        # As in life: they were signed in, then an Owner turned them off.
        owner = MembershipFactory(owner=True)
        person = MembershipFactory(business=owner.business)
        client.force_login(person.user)
        turn_off(owner.business, person.pk, by=owner.user)
        return owner.business
    member = MembershipFactory(role=Role(visitor))
    client.force_login(member.user)
    return member.business


def answer_of(client, address, method="GET"):
    """What the page answers: its status code, or the address it sends the visitor to."""
    response = client.generic(method, address)
    return urlsplit(response.url).path if response.status_code == 302 else response.status_code


PAGES = found_pages(get_resolver())


def test_role_11_every_page_has_a_row_and_every_row_a_page():
    assert MATRIX.keys() == PAGES.keys()


def test_every_row_answers_every_visitor():
    assert {name: set(VISITORS) - row.keys() for name, row in MATRIX.items()} == dict.fromkeys(
        MATRIX, set()
    )


def test_every_page_carries_a_mark_with_a_known_permission():
    problems = {name: mark_problem(found.callback) for name, found in PAGES.items()}

    assert {name: problem for name, problem in problems.items() if problem} == {}


@pytest.mark.django_db
@pytest.mark.parametrize("visitor", VISITORS)
@pytest.mark.parametrize("name", sorted(PAGES))
def test_role_11_each_visitor_gets_in_or_is_refused(client, name, visitor):
    business = sign_in_as(client, visitor)

    assert answer_of(client, address_of(name, business)) == MATRIX[name][visitor]


@pytest.mark.django_db
@pytest.mark.parametrize("name", sorted(PAGES))
def test_role_11_a_save_is_refused_to_everyone_whom_the_page_is_shut_to(name):
    """Sent as a save is, with a POST. The others may be refused for what they sent, and never for
    who they are."""
    shut = {visitor: is_said for visitor, is_said in MATRIX[name].items() if is_said in NO_WAY_IN}
    answers = {}
    for visitor in VISITORS:
        client = Client()
        business = sign_in_as(client, visitor)
        answers[visitor] = answer_of(client, address_of(name, business), "POST")

    assert {visitor: answers[visitor] for visitor in shut} == shut
    assert 403 not in {answers[visitor] for visitor in VISITORS if visitor not in shut}


@pytest.mark.django_db
def test_no_page_takes_a_save_that_does_not_come_from_our_own_page():
    """Another site can make a browser send a form here, and never knows its safety code (CSRF)."""
    client = Client(enforce_csrf_checks=True)
    business = sign_in_as(client, OWNER)

    let_in = [
        name
        for name in sorted(PAGES)
        if "This page was open too long" not in client.post(address_of(name, business)).text
    ]

    assert let_in == []


def test_every_page_with_a_key_says_what_its_key_is():
    with_a_key = {name for name, found in PAGES.items() if found.pattern.converters}

    assert with_a_key == RECORD_PAGES.keys() | NEW_KEY_PAGES


def as_saved(record):
    """Every column of a record as saved."""
    record.refresh_from_db()
    return {field.attname: getattr(record, field.attname) for field in record._meta.concrete_fields}


def answers_to(client, name, key):
    """The answer to a GET and to a POST for this key."""
    address = address_with(name, key)
    return client.get(address).status_code, client.post(address).status_code


@pytest.mark.django_db
@pytest.mark.parametrize("name", sorted(RECORD_PAGES))
def test_bus_5_a_record_of_another_business_is_not_found_and_stays_as_it_was(client, name):
    sign_in_as(client, OWNER)
    theirs = RECORD_PAGES[name]()
    before = as_saved(theirs)
    # A page that only shows refuses every POST before it reads the key.
    refused = {(404, 404), (404, 405)}

    answers = answers_to(client, name, theirs.pk)

    assert answers in refused
    # A key that does not exist answers the same, so nobody learns which keys do.
    assert answers_to(client, name, uuid.uuid7()) == answers
    assert as_saved(theirs) == before


def hidden_boxes(form_class):
    return [name for name, field in form_class.base_fields.items() if field.widget.is_hidden]


def test_role_9_no_form_hides_a_box(our_forms):
    found = {form: names for form in our_forms if (names := hidden_boxes(form))}

    assert found == {}, "Leave the box out of this role's form, never hide it."


def test_role_9_a_hidden_box_is_caught():
    class PlantedForm(forms.Form):
        shown = forms.CharField()
        rent = forms.CharField(widget=forms.HiddenInput)

    assert hidden_boxes(PlantedForm) == ["rent"]


# ---------------------------------------------------------------------------
# The matrix itself is tested on planted pages.


@page(every_member=True)
def everyones_page(request):
    return HttpResponse("ok")


@page("users.manage_users")
def owners_page(request):
    return HttpResponse("ok")


@page("users.no_such_permission")
def wrongly_marked_page(request):
    return HttpResponse("ok")


def unmarked_page(request):
    return HttpResponse("ok")


# Public: only the test above asks it.
@login_not_required
def public_page(request):
    return HttpResponse("ok")


planted = [
    path("everyone/", everyones_page, name="everyone"),
    path("owners/", owners_page, name="owners"),
    path("wrong/", wrongly_marked_page, name="wrong"),
    path("unmarked/", unmarked_page, name="unmarked"),
    path("public/", public_page, name="public"),
]
urlpatterns = [
    path("planted/", include((planted, "planted"))),
    path("health/", unmarked_page, name="health"),
]

NO_ROLE = row(owner=403, accountant=403, office=403, godown=403)
PLANTED_MATRIX = {
    "planted:everyone": row(owner=200, accountant=200, office=200, godown=200),
    "planted:owners": row(owner=200, accountant=403, office=403, godown=403),
    "planted:wrong": NO_ROLE,
    "planted:unmarked": NO_ROLE,
    "planted:public": dict.fromkeys(VISITORS, 200),
}


def test_the_walk_finds_every_page_and_names_the_ones_with_a_wrong_mark():
    pages = found_pages(get_resolver(__name__))

    assert pages.keys() == PLANTED_MATRIX.keys()
    assert {name for name, found in pages.items() if mark_problem(found.callback)} == {
        "planted:wrong",
        "planted:unmarked",
    }


@pytest.mark.django_db
@pytest.mark.urls(__name__)
@pytest.mark.parametrize("visitor", VISITORS)
def test_the_matrix_tells_every_kind_of_visitor_apart(client, visitor):
    sign_in_as(client, visitor)

    answers = {name: answer_of(client, reverse(name)) for name in PLANTED_MATRIX}

    assert answers == {name: answers_of[visitor] for name, answers_of in PLANTED_MATRIX.items()}
