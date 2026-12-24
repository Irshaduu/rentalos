"""The pages of the customers (docs/SCREENS.md; docs/rules/bookings.md, Customers).

The rules of a customer are tested at the services and selectors of customers. Here: the pages,
with htmx and without, and what each role gets on them.
"""

import re
import uuid
from html import unescape

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from apps.bookings.services import put_together
from apps.bookings.tests.factories import BookingFactory
from apps.businesses.tests.factories import BusinessFactory
from apps.core.tests.page_reader import boxes_of
from apps.customers.models import Customer, Kind
from apps.customers.tests.factories import CustomerFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory, UserFactory

LIST = "/customers/"
IN_A_BOX = {"HX-Request": "true"}

pytestmark = pytest.mark.django_db


@pytest.fixture
def business():
    return BusinessFactory()


@pytest.fixture
def signed_in(client, business):
    """Signs this browser in as a person of the business with this role."""

    def sign_in(role=Role.OFFICE_STAFF):
        client.force_login(MembershipFactory(business=business, role=role).user)

    return sign_in


@pytest.fixture
def pearl(business):
    return CustomerFactory(business=business, name="Pearl Events", phone="+919000000001")


def page_of(customer):
    return reverse("bookings:customer", args=[customer.pk])


def edit_of(customer):
    return reverse("bookings:edit_customer", args=[customer.pk])


def customers_of(business):
    return Customer.objects.for_business(business)


def notices(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def words(html):
    """The page's words as a person reads them, with no tags."""
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


# ---------------------------------------------------------------------------
# The list, and one customer


def test_cust_3_the_list_shows_each_customer_with_their_place(client, signed_in, business, pearl):
    signed_in()
    CustomerFactory(business=business, name="Pearl Events", place="Other Town", kind=Kind.PARTY)
    CustomerFactory(name="Theirs")

    said = words(client.get(LIST).text)

    assert "2 customers." in said
    assert "Pearl Events Other Town Direct party 0 bookings P Pearl Events Sample Town" in said
    assert "Theirs" not in said


def test_an_empty_list_says_what_a_customer_is_for(client, signed_in):
    signed_in()

    html = client.get(LIST).text

    assert "No customers yet" in html
    assert "Add customer" in html
    assert 'role="search"' not in html


def test_cust_4_the_search_as_it_is_typed_gets_only_what_changes(
    client, signed_in, business, pearl
):
    signed_in()
    CustomerFactory(business=business, name="Grand Weddings")
    asked = {"q": " PEARL "}

    page = client.get(LIST, asked)
    part = client.get(LIST, asked, headers=IN_A_BOX)

    assert "<html" in page.text
    assert "<html" not in part.text
    assert part["HX-Replace-Url"] == "/customers/?q=PEARL"
    for html in [page.text, part.text]:
        assert "<mark>Pearl</mark> Events" in html
        assert "Grand Weddings" not in html
        assert "Showing 1 of 2 customers." in words(html)
    by_phone = client.get(LIST, {"q": "+91 90000 00001"}, headers=IN_A_BOX)
    assert "Pearl Events" in by_phone.text


def test_a_search_that_finds_nobody_says_so_with_a_way_back(client, signed_in, pearl):
    signed_in()

    # The whole page, and what the search asks for as it is typed.
    for headers in [None, IN_A_BOX]:
        said = client.get(LIST, {"q": "<b>zz"}, headers=headers).text

        assert 'No customer matches "&lt;b&gt;zz".' in said
        assert '<a class="btn" href="/customers/">Clear the search</a>' in said


def test_role_19_and_role_44_the_accountant_sees_customers_and_changes_none(
    client, signed_in, pearl
):
    signed_in(Role.ACCOUNTANT)

    listed, one = client.get(LIST).text, client.get(page_of(pearl)).text

    assert "Pearl Events" in listed
    assert "/customers/new/" not in listed
    assert 'href="tel:+919000000001"' in one
    assert "/edit/" not in one


def test_a_customers_page_shows_the_number_as_people_read_it(client, signed_in, business, pearl):
    signed_in()

    html = client.get(page_of(pearl)).text

    assert "Event company, Sample Town. 90000 00001" in words(html)
    assert 'href="tel:+919000000001"' in html
    # With no number there is nobody to call.
    bare = CustomerFactory(business=business, name="Bare", phone="", place="", kind=Kind.PARTY)
    html = client.get(page_of(bare)).text
    assert "tel:" not in html
    assert "Bare Direct party Edit" in words(html)


# ---------------------------------------------------------------------------
# Adding one


@pytest.fixture
def adds(client):
    """Sends the form of a new customer, with any box changed by the test."""

    def send(key=None, headers=None, **typed):
        boxes = {
            "name": "Grand Weddings",
            "phone": "90000 00002",
            "kind": "company",
            "place": "Sample Town",
        } | typed
        address = reverse("bookings:new_customer", args=[key or uuid.uuid7()])
        return client.post(address, boxes, headers=headers)

    return send


def test_cust_1_a_customer_is_added_and_their_page_opens(client, signed_in, adds, business):
    signed_in()
    key = uuid.uuid7()

    response = adds(key)

    assert response.url == f"/customers/{key}/"
    assert notices(response) == ["Saved. Grand Weddings is in your customers."]
    assert customers_of(business).get(pk=key).phone == "+919000000002"
    # From a box over the page, the whole page goes on.
    in_a_box = adds(phone="", headers=IN_A_BOX)
    assert in_a_box["HX-Redirect"].startswith("/customers/")


def test_a_new_form_has_the_usual_kind_picked(client, signed_in):
    signed_in()

    html = client.get(reverse("bookings:new_customer", args=[uuid.uuid7()]), headers=IN_A_BOX).text

    assert "<html" not in html
    boxes = boxes_of(html, "customer")
    assert (boxes["name"], boxes["phone"], boxes["kind"], boxes["place"]) == ("", "", "company", "")


def test_cust_2_a_taken_number_names_who_has_it_with_the_way_to_them(
    signed_in, adds, business, pearl
):
    signed_in()

    refused = adds(phone="+91-90000-00001", headers=IN_A_BOX)

    assert refused.status_code == 422
    assert "Pearl Events, Sample Town has this number already." in refused.text
    assert f'href="{page_of(pearl)}"' in refused.text
    assert "Open this customer" in words(refused.text)
    # Nothing typed is lost, and the box with the problem has the keyboard.
    boxes = boxes_of(refused.text, "customer")
    assert (boxes["name"], boxes["place"]) == ("Grand Weddings", "Sample Town")
    assert re.search(r'<input[^>]*name="phone"[^>]*autofocus', refused.text)
    assert customers_of(business).count() == 1


def test_a_wrong_box_says_what_to_type(signed_in, adds, business):
    signed_in()

    refused = adds(name=" ", phone="90000", kind="")

    said = words(refused.text).replace("&#x27;", "'")
    assert "Type the customer's name." in said
    assert "Type one whole number, like 90000 00001." in said
    assert "Pick who books." in said
    assert boxes_of(refused.text, "customer")["phone"] == "90000"
    assert not customers_of(business).exists()


def test_cust_1_the_same_form_sent_twice_adds_one_and_both_answers_say_so(
    signed_in, adds, business
):
    signed_in()
    key = uuid.uuid7()

    answers = [adds(key), adds(key, name=" Grand  Weddings", phone="9000000002")]

    assert [answer.url for answer in answers] == [f"/customers/{key}/"] * 2
    # The second answer still holds the first one's line, which no page has shown yet.
    assert set(notices(answers[1])) == {"Saved. Grand Weddings is in your customers."}
    assert customers_of(business).count() == 1


def test_an_old_form_brought_back_by_back_says_nothing_new_was_saved(
    client, signed_in, adds, business, pearl
):
    signed_in()

    response = adds(pearl.pk, name="Another one", phone="")

    assert response.url == LIST
    assert notices(response) == [
        "Nothing new was saved: this form already added Pearl Events. Press Add customer for the "
        "next one."
    ]
    assert customers_of(business).get() == pearl
    opened = client.get(reverse("bookings:new_customer", args=[pearl.pk]))
    assert opened.url == page_of(pearl)


# ---------------------------------------------------------------------------
# Changing one


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ({"name": "Pearl Weddings"}, "Saved. Pearl Weddings is changed."),
        ({"kind": "party"}, "Saved. Pearl Events is changed."),
        # The same number in another shape is no change.
        ({"phone": "+91 90000 00001"}, "Nothing changed, so nothing was saved."),
    ],
)
def test_an_edit_says_what_was_saved(client, signed_in, business, pearl, typed, said):
    signed_in()
    boxes = boxes_of(client.get(edit_of(pearl)).text, "customer")
    assert boxes["phone"] == "90000 00001"

    response = client.post(edit_of(pearl), boxes | typed)

    assert response.url == page_of(pearl)
    assert notices(response) == [said]
    saved = customers_of(business).get()
    assert saved.phone == "+919000000001"
    assert (saved.name, saved.kind) == (
        typed.get("name", "Pearl Events"),
        typed.get("kind", "company"),
    )


def test_two_people_with_one_customer_open_never_undo_each_others_work(
    client, signed_in, business, pearl
):
    signed_in()
    first, second = (boxes_of(client.get(edit_of(pearl)).text, "customer") for _ in range(2))

    client.post(edit_of(pearl), first | {"phone": "90000 00005", "kind": "party"})
    client.post(edit_of(pearl), second | {"place": "Other Town"})

    saved = customers_of(business).get()
    assert (saved.phone, saved.kind, saved.place) == ("+919000000005", "party", "Other Town")


def test_cust_2_an_edit_to_a_taken_number_names_who_has_it(client, signed_in, business, pearl):
    signed_in()
    other = CustomerFactory(business=business, name="Grand Weddings")
    boxes = boxes_of(client.get(edit_of(other)).text, "customer")

    refused = client.post(edit_of(other), boxes | {"phone": "9000000001"}, headers=IN_A_BOX)

    assert refused.status_code == 422
    assert "Pearl Events, Sample Town has this number already." in refused.text
    assert f'href="{page_of(pearl)}"' in refused.text
    # Sent again with a free number, it saves: the box still holds what the page opened with.
    again = boxes_of(refused.text, "customer") | {"phone": "90000 00009"}
    assert client.post(edit_of(other), again, headers=IN_A_BOX).status_code == 204
    other.refresh_from_db()
    assert other.phone == "+919000000009"


def test_a_name_is_shown_as_typed_never_as_html(client, signed_in, business):
    signed_in()
    customer = CustomerFactory(business=business, name="<b>Pearl</b> & Co")

    for address in [LIST, f"{LIST}?q=co", page_of(customer), edit_of(customer)]:
        html = client.get(address).text
        assert "&lt;b&gt;Pearl&lt;/b&gt; &amp; " in html
        assert "<b>Pearl" not in html


# ---------------------------------------------------------------------------
# Their bookings


@pytest.fixture
def books(office):
    """Makes an estimate for this customer, in the business of these tests."""

    def book(customer, **more):
        return BookingFactory(branch=office, customer=customer, **more)

    return book


@pytest.fixture
def office(client, business):
    """The branch of a person of the office who is signed in here."""
    member = MembershipFactory(business=business, role=Role.OFFICE_STAFF)
    client.force_login(member.user)
    return member.branch


def test_cust_6_a_customers_page_shows_their_bookings_and_nobody_elses(
    client, business, books, pearl
):
    theirs = books(pearl, event="Nikah")
    books(CustomerFactory(business=business), event="Housewarming")

    html = client.get(page_of(pearl)).text

    assert f'href="{reverse("bookings:booking", args=[theirs.pk])}"' in html
    assert "Nikah, Sample Town" in words(html)
    assert "Housewarming" not in html


def test_a_bill_to_make_is_said_on_a_customers_page_too(client, signed_in, books, pearl):
    books(pearl, status="back")
    signed_in(Role.ACCOUNTANT)

    assert "Bill to make" in words(client.get(page_of(pearl)).text)


def test_a_customer_with_no_booking_yet_says_so(client, office, pearl):
    assert "No bookings yet" in client.get(page_of(pearl)).text


def test_cust_6_the_list_says_how_many_bookings_each_has(client, books, pearl):
    for status in ("estimate", "booked", "cancelled"):
        books(pearl, status=status)

    assert "Pearl Events Sample Town 2 bookings" in words(client.get(LIST).text)


# ---------------------------------------------------------------------------
# A customer that was typed twice


@pytest.fixture
def perl(business):
    return CustomerFactory(business=business, name="Perl Events", place="", phone="")


def together_of(customer):
    return reverse("bookings:put_together", args=[customer.pk])


def test_cust_8_the_box_offers_those_with_nearly_the_same_name(
    client, office, business, pearl, perl
):
    CustomerFactory(business=business, name="Grand Weddings")
    assert f'href="{together_of(perl)}"' in client.get(page_of(perl)).text

    html = client.get(together_of(perl), headers=IN_A_BOX).text

    assert "<html" not in html
    assert re.findall(r'name="right" value="([^"]*)"', html) == [str(pearl.pk)]
    assert "Pearl Events Sample Town, 90000 00001" in words(html)
    assert "It cannot be undone." in html


def test_cust_8_any_other_is_found_as_a_name_is_typed(client, office, business, pearl, perl):
    grand = CustomerFactory(business=business, name="Grand Weddings")

    def found(typed):
        part = client.get(together_of(perl), {"q": typed}, headers=IN_A_BOX).text
        assert "<form" not in part
        return part

    assert f'value="{grand.pk}"' in found("grand")
    # Never the customer itself, and nobody is no end of the way.
    assert 'No other customer matches "perl".' in unescape(found("perl"))
    for n in range(8):
        CustomerFactory(business=business, name=f"Lotus {n}")
    many = found("lotus")
    assert many.count('name="right"') == 6
    assert "2 more match. Type more of the name." in many
    # With no script the whole page comes back, with the same ones to pick from.
    page = client.get(together_of(perl), {"q": "grand"}).text
    assert "<html" in page
    assert f'value="{grand.pk}"' in page


def test_cust_8_the_bookings_go_to_the_right_one_whose_page_opens(
    client, office, books, pearl, perl
):
    booking = books(perl)
    sent = {"right": pearl.pk}

    answers = [client.post(together_of(perl), sent, headers=IN_A_BOX) for _ in range(2)]

    # A second tap finds it done, and says the same.
    assert [answer["HX-Redirect"] for answer in answers] == [page_of(pearl)] * 2
    assert set(notices(answers[1])) == {"Put together. Every booking of both is here now."}
    booking.refresh_from_db()
    assert booking.customer == pearl
    assert "Perl Events" not in client.get(LIST).text
    assert client.get(page_of(perl)).status_code == 404


def picks(html):
    return dict(re.findall(r'name="right" value="([^"]*)"( checked)?', html))


def test_cust_8_the_pick_stays_while_a_name_is_typed(client, office, business, pearl, perl):
    grand = CustomerFactory(business=business, name="Grand Weddings")

    def found(typed):
        asked = {"q": typed, "right": pearl.pk}
        return client.get(together_of(perl), asked, headers=IN_A_BOX).text

    assert picks(found("pear")) == {str(pearl.pk): " checked"}
    assert picks(found("grand")) == {str(pearl.pk): " checked", str(grand.pk): ""}
    # With nobody found, only the pick is there, and the page still says so.
    nobody = found("zzz")
    assert picks(nobody) == {str(pearl.pk): " checked"}
    assert 'No other customer matches "zzz".' in unescape(nobody)
    # A pick below the ones that fit is shown, and counted once.
    last = [CustomerFactory(business=business, name=f"Lotus {n}") for n in range(8)][-1]
    many = client.get(together_of(perl), {"q": "lotus", "right": last.pk}, headers=IN_A_BOX).text
    assert picks(many)[str(last.pk)] == " checked"
    assert (len(picks(many)), "1 more matches." in many) == (7, True)


def test_cust_8_a_refused_form_keeps_the_search(client, office, business, pearl, perl):
    grand = CustomerFactory(business=business, name="Grand Weddings")
    for headers in (IN_A_BOX, None):
        no_pick = client.post(together_of(perl), {"q": "grand"}, headers=headers).text

        assert "Pick the right one." in no_pick
        assert re.search(r'type="search" name="q" value="grand"', no_pick)
        assert '<input type="hidden" name="q" value="grand">' in no_pick
        assert picks(no_pick) == {str(grand.pk): ""}


def test_cust_8_one_put_together_with_another_meanwhile_is_said_on_the_list(
    client, office, business, pearl, perl
):
    grand = CustomerFactory(business=business, name="Grand Weddings")
    put_together(business, perl.pk, grand.pk, UserFactory())

    response = client.post(together_of(perl), {"right": pearl.pk}, headers=IN_A_BOX)

    assert response["HX-Redirect"] == LIST
    assert notices(response) == ["Perl Events was put together with another customer already."]


def test_cust_8_the_right_one_must_be_picked_and_be_ours(client, office, pearl, perl):
    for right in ({}, {"right": CustomerFactory().pk}, {"right": "nobody"}):
        refused = client.post(together_of(perl), right, headers=IN_A_BOX)

        assert refused.status_code == 422
        assert "Pick the right one." in refused.text
    same = client.post(together_of(perl), {"right": perl.pk}, headers=IN_A_BOX)
    assert "This is the same customer. Pick the other one." in same.text
    perl.refresh_from_db()
    assert perl.right_one is None


def test_role_19_the_accountant_puts_nobody_together(client, signed_in, pearl):
    signed_in(Role.ACCOUNTANT)

    assert "typed twice" not in client.get(page_of(pearl)).text
