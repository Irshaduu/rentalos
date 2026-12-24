"""What the papers print about the business (docs/rules/papers.md, Business details)."""

import threading

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404
from PIL import Image

from apps.businesses.tests.factories import BusinessFactory
from apps.core.pictures import read_picture
from apps.core.tests.at_once import at_once, wait_for_a_lock
from apps.core.tests.photos import file_of, picture_in, two_colours
from apps.users.models import BusinessDetails
from apps.users.selectors import details_of, logo_bytes
from apps.users.services import DETAILS, logo_from, save_business_details, turn_off
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

#: Every box filled in, as a form hands them over.
ALL = {
    "name": "Sample Rentals",
    "address": "12 Market Road\nSample Town 600001",
    "phone": "+919000000001",
    "second_phone": "+919000000002",
    "how_to_pay": "UPI: sample@bank",
    "estimate_note": "This estimate is good for 15 days.",
    "bill_note": "Thank you.",
}


@pytest.fixture
def owner(db):
    return MembershipFactory(owner=True)


def saves(member, **changes):
    return save_business_details(member.business, member.user, changes=changes)


def rows(member):
    return BusinessDetails.objects.for_business(member.business)


def values(details):
    return {name: getattr(details, name) for name in ALL}


# ---------------------------------------------------------------------------
# Until they are filled in


@pytest.mark.django_db
def test_paper_17_until_they_are_filled_in_there_is_only_the_businesss_name():
    business = BusinessFactory(name="Sample Rentals")

    details = details_of(business)

    assert values(details) == dict.fromkeys(ALL, "") | {"name": "Sample Rentals"}
    assert not details.logo
    # Nothing was saved, so the Overview can remind the Owner.
    assert details._state.adding
    assert not BusinessDetails.objects.for_business(business).exists()


# ---------------------------------------------------------------------------
# Each save is kept


def test_paper_16_a_save_keeps_every_detail_with_who_and_when(owner, monkeypatch):
    saved = saves(owner, **ALL, logo=two_colours(200, 80))

    details = details_of(owner.business)
    assert details == saved
    assert values(details) == ALL
    assert picture_in(details.logo).size == (200, 80)
    assert details.made_by == owner.user
    assert details.made_at is not None
    # No name of a detail is missing from the list the service takes.
    assert set(DETAILS) == ALL.keys() | {"logo"}


def test_paper_3_a_save_leaves_the_details_of_an_older_paper_as_they_were(owner):
    first = saves(owner, **ALL, logo=two_colours(200, 80))

    second = saves(owner, name="Sample Event Rentals", logo=None)

    assert rows(owner).count() == 2
    old = rows(owner).get(pk=first.pk)
    assert (values(old), bytes(old.logo)) == (ALL, first.logo)
    assert (second.name, second.logo) == ("Sample Event Rentals", b"")
    assert details_of(owner.business) == second


def test_paper_3_a_saved_row_is_never_changed_or_deleted(owner):
    saved = saves(owner, **ALL)

    saved.name = "Another name"
    with pytest.raises(TypeError, match="written once"):
        saved.save()
    with pytest.raises(TypeError, match="written once"):
        saved.delete()
    with pytest.raises(TypeError, match="written once"):
        rows(owner).update(name="Another name")
    assert details_of(owner.business).name == "Sample Rentals"


def test_paper_16_what_is_not_given_stays_as_it_is(owner):
    saves(owner, **ALL, logo=two_colours(200, 80))

    saved = saves(owner, phone="+919000000003")

    assert values(saved) == ALL | {"phone": "+919000000003"}
    assert picture_in(saved.logo).size == (200, 80)


def test_paper_16_a_save_with_nothing_new_adds_no_row(owner):
    first = saves(owner, **ALL, logo=two_colours(200, 80))

    assert saves(owner) == first
    # The same form, sent twice.
    assert saves(owner, **ALL, logo=two_colours(200, 80)) == first
    assert rows(owner).count() == 1


@pytest.mark.django_db
def test_paper_17_the_first_save_of_only_the_name_that_shows_already_adds_no_row():
    member = MembershipFactory(owner=True, business=BusinessFactory(name="Sample Rentals"))

    assert saves(member, name="Sample Rentals")._state.adding
    assert not rows(member).exists()


def test_paper_16_what_was_typed_is_tidied_and_only_the_address_keeps_its_lines(owner):
    saved = saves(
        owner,
        name="  Sample   Rentals ",
        address=" 12  Market Road \r\n\r\n Sample Town ",
        phone="090000 00001",
        estimate_note="Good for\n15 days.",
    )

    assert saved.name == "Sample Rentals"
    assert saved.address == "12 Market Road\nSample Town"
    assert saved.phone == "+919000000001"
    assert saved.estimate_note == "Good for 15 days."


@pytest.mark.parametrize(
    ("wrong", "box"),
    [
        ({"name": " "}, "name"),
        ({"name": "\u200d"}, "name"),
        ({"phone": "12"}, "phone"),
        ({"bill_note": "x" * 301}, "bill_note"),
    ],
)
def test_paper_16_what_cannot_be_printed_is_refused_and_nothing_is_saved(owner, wrong, box):
    with pytest.raises(ValidationError) as refused:
        saves(owner, **ALL | wrong)

    assert refused.value.error_dict.keys() == {box}
    assert not rows(owner).exists()


def test_paper_16_a_name_that_is_no_detail_is_a_mistake_in_the_code(owner):
    with pytest.raises(ValueError, match="no made_by, rent"):
        saves(owner, rent=5, made_by=owner.user)


@pytest.mark.parametrize(
    ("column", "change"),
    [
        ("phone", "UPDATE users_businessdetails SET phone = %s WHERE id = %s"),
        ("second_phone", "UPDATE users_businessdetails SET second_phone = %s WHERE id = %s"),
    ],
)
def test_postgresql_keeps_a_phone_number_only_in_its_one_form(owner, column, change):
    details = BusinessDetailsFactory(business=owner.business)

    # The model puts a number in its form by itself, so only SQL can try another one.
    with (
        pytest.raises(IntegrityError, match=f"users_businessdetails_{column}_kept_form"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(change, ["90000 00001", details.pk])


# ---------------------------------------------------------------------------
# Two people at once


@pytest.mark.django_db(transaction=True)
def test_paper_16_two_owners_who_save_at_one_moment_both_keep_their_change():
    member = MembershipFactory(owner=True)
    other = MembershipFactory(owner=True, business=member.business)
    saves(member, **ALL)

    at_once(
        lambda: saves(member, address="1 New Road"),
        lambda: saves(other, phone="+919000000003"),
    )

    details = details_of(member.business)
    assert values(details) == ALL | {"address": "1 New Road", "phone": "+919000000003"}
    assert rows(member).count() == 3


@pytest.mark.django_db(transaction=True)
def test_paper_16_a_save_that_waits_while_its_owner_is_turned_off_is_refused():
    member = MembershipFactory(owner=True)
    other = MembershipFactory(owner=True, business=member.business)
    turned_off = threading.Event()

    def turn_off_slowly():
        with transaction.atomic():
            turn_off(member.business, other.pk, by=member.user)
            turned_off.set()
            wait_for_a_lock()

    def save_meanwhile():
        turned_off.wait(timeout=10)
        return saves(other, name="Another name")

    _off, answer = at_once(turn_off_slowly, save_meanwhile)

    assert isinstance(answer, PermissionDenied)
    assert not rows(member).exists()


# ---------------------------------------------------------------------------
# The logo


def test_paper_18_a_big_logo_is_made_smaller_and_keeps_its_shape():
    logo = picture_in(logo_from(two_colours(3000, 1000)))

    assert (logo.format, logo.size) == ("PNG", (800, 267))


def test_paper_18_a_small_logo_is_never_made_bigger_and_keeps_its_exact_colours():
    picture = two_colours(120, 60)

    logo = picture_in(logo_from(picture))

    assert logo.size == (120, 60)
    assert logo.getpixel((5, 5)) == picture.getpixel((5, 5))
    assert logo.getpixel((5, 55)) == picture.getpixel((5, 55))


def test_paper_18_a_logo_keeps_its_clear_parts():
    clear = Image.new("RGBA", (1600, 800), (0, 0, 0, 0))
    clear.paste((20, 60, 200, 255), (0, 0, 800, 800))

    logo = picture_in(logo_from(read_picture(file_of(clear, "PNG"))))

    assert logo.mode == "RGBA"
    assert logo.getpixel((700, 200))[3] == 0
    assert logo.getpixel((100, 200)) == (20, 60, 200, 255)


def test_paper_18_nothing_else_of_the_file_is_kept():
    exif = Image.Exif()
    exif[0x010E] = "Taken at home"
    sent = file_of(two_colours(200, 80), exif=exif, comment=b"Taken at home")

    kept = logo_from(read_picture(sent))

    assert b"Taken" not in kept
    assert not picture_in(kept).info


def test_paper_18_making_the_logo_leaves_the_picture_it_was_given_alone():
    picture = two_colours(1600, 800)

    logo_from(picture)

    assert picture.size == (1600, 800)


def test_paper_18_each_save_answers_with_its_own_logo_and_one_without_is_not_found(owner):
    first = saves(owner, **ALL, logo=two_colours(200, 80))
    second = saves(owner, logo=two_colours(100, 80))
    third = saves(owner, logo=None)

    assert picture_in(logo_bytes(owner.business, first.pk)).size == (200, 80)
    assert picture_in(logo_bytes(owner.business, second.pk)).size == (100, 80)
    with pytest.raises(Http404):
        logo_bytes(owner.business, third.pk)
    with pytest.raises(Http404):
        logo_bytes(BusinessFactory(), first.pk)
