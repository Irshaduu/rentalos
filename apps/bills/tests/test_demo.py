"""The command that fills a database with a made-up business (docs/ARCHITECTURE.md)."""

import io
import re

import pytest
from django.apps import apps
from django.contrib.auth import authenticate
from django.core.management import CommandError, call_command

from apps.bills.management.commands import demo as command
from apps.bills.management.commands.demo import CUSTOMERS, DEMO, ITEMS, NAME, OWNER
from apps.businesses.models import Business, BusinessModel
from apps.businesses.tests.factories import BusinessFactory
from apps.customers.models import Customer
from apps.stock.models import CountChange, Item, PriceChange
from apps.stock.selectors import stock_list
from apps.stock.services import edit_item
from apps.users.models import Role
from apps.users.selectors import details_of, membership_of, people_of
from apps.users.services import edit_user, turn_off
from apps.users.tests.factories import MembershipFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def on_the_laptop(settings):
    """The tests run with DEBUG off, as a server does. The laptop has it on."""
    settings.DEBUG = True


@pytest.fixture
def without_bookings(monkeypatch):
    """For the tests about something else: the bookings take most of the command's time."""
    monkeypatch.setattr(command, "make_bookings", lambda *_: None)


def demo(*options):
    out = io.StringIO()
    call_command("demo", *options, stdout=out)
    return out.getvalue()


def the_demo():
    return Business.objects.get(pk=DEMO)


def signed_in_by(said):
    """The memberships that the printed codes let in, each by its role."""
    people = [
        authenticate(None, letter_code_secret=code)
        for code in re.findall(r"[A-Z]{4}-[A-Z]{4}", said)
    ]
    return {membership_of(person).role: membership_of(person) for person in people if person}


def rows_of(business):
    """Every saved row of this business, with what it holds."""
    # not for_branch: the test looks at everything there is.
    return {
        model: list(model.objects.for_business(business).order_by("pk").values())
        for model in apps.get_models()
        if issubclass(model, BusinessModel)
    }


def test_each_role_signs_in_with_its_printed_code(without_bookings):
    signed_in = signed_in_by(demo())

    assert set(signed_in) == set(Role.values)
    assert {member.business for member in signed_in.values()} == {the_demo()}


def test_stock_the_customers_and_the_business_details_have_something_to_show(without_bookings):
    demo()

    business = the_demo()
    owner = membership_of(people_of(business).get(role=Role.OWNER).user)
    stock = stock_list(business, owner.branch, with_prices=True)
    listed = {shelf.category.name: len(shelf.rows) for shelf in stock.shelves}
    assert listed == {category: len(rows) for category, rows in ITEMS.items()}
    assert [item.name for item in stock.no_price] == ["Antique brass samovar"]
    assert Customer.objects.for_business(business).count() == len(CUSTOMERS)
    details = details_of(business)
    assert details.name == NAME and details.address and details.logo


def test_the_changes_are_made_by_a_person_whose_role_may_make_them(without_bookings):
    demo()

    people = people_of(the_demo())
    counted = CountChange.objects.for_business(the_demo()).exclude(why="first")
    priced = PriceChange.objects.for_business(the_demo())
    assert {one.made_by for one in counted} == {people.get(role=Role.GODOWN_MANAGER).user}
    assert {one.made_by for one in priced} == {people.get(role=Role.ACCOUNTANT).user}


def test_a_second_run_changes_nothing_and_gives_new_codes():
    first = demo()
    business = the_demo()
    owner = people_of(business).get(role=Role.OWNER).user
    item = Item.objects.for_business(business).first()
    edit_item(business, item.pk, owner, changes={"name": "Changed by hand"})
    before = rows_of(business)

    second = demo()

    assert "Nothing in it was changed" in second
    # Its bookings grow old, so it says how to begin again.
    assert "manage.py flush" in second
    assert rows_of(business) == before
    assert Business.objects.count() == 1
    # A new code ends the one before it.
    assert signed_in_by(first) == {}
    assert set(signed_in_by(second)) == set(Role.values)


def test_the_codes_follow_the_people_as_they_are_now(without_bookings):
    demo()
    business = the_demo()
    owner, accountant, office, godown = (people_of(business).get(role=role) for role in Role.values)
    turn_off(business, accountant.pk, by=owner.user)
    edit_user(business, office.pk, by=owner.user, role=Role.ACCOUNTANT)

    said = demo()

    assert accountant.user.shown_name() not in said
    assert signed_in_by(said) == {
        Role.OWNER: owner,
        Role.ACCOUNTANT: office,
        Role.GODOWN_MANAGER: godown,
    }


@pytest.mark.parametrize("environment", ["production", ""])
def test_the_real_server_is_refused_whatever_a_person_types(settings, environment):
    """The shells of the two servers look alike, and nothing in a real business is ever deleted.
    One that does not say what it is counts as the real one."""
    settings.DEBUG = False
    settings.SENTRY_ENVIRONMENT = environment

    for typed in ((), ("--staging",)):
        with pytest.raises(CommandError, match="may be the server of a real business"):
            demo(*typed)

    assert not Business.objects.exists()


def test_staging_is_filled_when_the_person_says_so_too(settings, without_bookings):
    settings.DEBUG = False
    settings.SENTRY_ENVIRONMENT = "staging"

    with pytest.raises(CommandError, match="add --staging"):
        demo()
    assert not Business.objects.exists()

    assert set(signed_in_by(demo("--staging"))) == set(Role.values)


def test_a_real_business_with_the_same_name_is_never_touched(without_bookings):
    real = MembershipFactory(owner=True, business=BusinessFactory(name=NAME))
    before = rows_of(real.business)

    demo()
    said = demo()

    assert rows_of(real.business) == before
    assert real not in signed_in_by(said).values()


def test_when_somebody_has_its_owners_email_it_says_so_and_leaves_nothing():
    _name, email = OWNER
    MembershipFactory(owner=True, user__email=email)

    with pytest.raises(CommandError, match="already has this email"):
        demo()

    assert Business.objects.count() == 1
