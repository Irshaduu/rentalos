"""A longer list never means more queries (CONTRIBUTING.md, Tests).

A page that asks the database once for each row gets slower with every row, and nobody sees it
until a business has thousands of them. So each page that shows rows is opened with a few rows and
with many, and must make the same number of queries.

Like the permission matrix, this test finds every page by itself, so a new page must say here
whether it shows rows.
"""

import pytest
from django.contrib.auth.decorators import login_not_required
from django.db import connection
from django.http import HttpResponse
from django.test.utils import CaptureQueriesContext
from django.urls import path, reverse
from test_permissions import PAGES

from apps.businesses.models import Branch
from apps.businesses.tests.factories import BranchFactory
from apps.customers.tests.factories import CustomerFactory
from apps.stock.tests.factories import (
    CountChangeFactory,
    ItemFactory,
    ItemPhotoFactory,
    NameChangeFactory,
    PriceChangeFactory,
)
from apps.users.tests.factories import MembershipFactory

FEW, MANY = 2, 12

#: Pages that show no rows.
NO_ROWS = {
    "users:start",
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
    # Their bookings come with the bookings.
    "bookings:customer",
    "bookings:new_customer",
    "bookings:edit_customer",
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
    """An item's box: one more change of its count, its price and its name, each by another
    person."""
    item = ItemFactory(business=member.business)

    def add_row():
        CountChangeFactory(branch=member.branch, item=item)
        PriceChangeFactory(business=member.business, item=item)
        NameChangeFactory(business=member.business, item=item)

    return reverse("stock:item", args=[item.pk]), add_row


def customers(member):
    """The customers: one more."""

    def add_row():
        CustomerFactory(business=member.business)

    return reverse("bookings:customers"), add_row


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
    "bookings:customers": customers,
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


def test_every_page_says_whether_it_shows_rows():
    assert NO_ROWS | WITH_ROWS.keys() == PAGES.keys()
    assert not NO_ROWS & WITH_ROWS.keys()


@pytest.mark.django_db
@pytest.mark.parametrize("name", sorted(WITH_ROWS))
def test_a_longer_list_means_no_more_queries(client, name):
    member = MembershipFactory(owner=True)
    client.force_login(member.user)

    address, add_row = WITH_ROWS[name](member)

    assert_same_queries(client, address, add_row)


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
