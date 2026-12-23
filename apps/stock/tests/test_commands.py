"""The developer's command that sets up a business (apps/stock/management/commands/)."""

import io

import pytest
from django.core.management import CommandError, call_command

from apps.businesses.models import Business
from apps.stock.models import Category
from apps.users.selectors import people_of
from apps.users.services import send_sign_in_code
from apps.users.tests.factories import MembershipFactory

EMAIL = "anjali@example.com"

pytestmark = pytest.mark.django_db


def set_up():
    out = io.StringIO()
    call_command("set_up_business", "Sample Rentals", "Anjali", EMAIL, stdout=out)
    return out.getvalue()


def test_a_business_is_set_up_and_its_owner_can_ask_for_a_code_at_once():
    said = set_up()

    assert "Sample Rentals is ready" in said
    owner = people_of(Business.objects.get()).get()
    assert owner.user.shown_name() == "Anjali"
    assert send_sign_in_code(EMAIL).user == owner.user


def test_stock_4_a_new_business_has_its_categories():
    set_up()

    categories = Category.objects.for_business(Business.objects.get()).order_by("place")
    assert [one.name for one in categories] == ["Counters", "Serving Vessels", "Cloths", "Premium"]


def test_a_refused_business_says_why_in_plain_words_and_leaves_nothing():
    MembershipFactory(owner=True, user__email=EMAIL)

    with pytest.raises(CommandError, match="already has this email"):
        set_up()

    assert Business.objects.count() == 1
