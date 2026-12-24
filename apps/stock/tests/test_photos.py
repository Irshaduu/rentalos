"""An item's photo (docs/rules/stock.md, Photos; ADR-0022).

What makes a file a picture is tested in apps/core/tests/test_pictures.py, and what the phone does
before it sends one in tests/js/photo.test.js and tests/e2e/test_stock.py.
"""

import re
import uuid
from decimal import Decimal

import pytest
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import ExifTags, Image, PngImagePlugin

from apps.businesses.tests.factories import GodownFactory
from apps.core.pictures import read_picture
from apps.core.tests.at_once import at_once
from apps.core.tests.photos import BLUE, file_of, is_near, photo_file, picture_in, two_colours
from apps.stock.models import Item, ItemPhoto
from apps.stock.selectors import find_item, photo_bytes, similar_items, stock_list
from apps.stock.services import add_item, photo_sizes, set_photo
from apps.stock.tests.factories import CategoryFactory, ItemFactory, ItemPhotoFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

LIST = "/stock/"
IN_A_BOX = {"HX-Request": "true"}
NO_PHOTO = SimpleUploadedFile("list.jpg", b"This is no photo.")

pytestmark = pytest.mark.django_db


def photos(business):
    return ItemPhoto.objects.for_business(business)


# ---------------------------------------------------------------------------
# The two sizes


def test_stock_17_the_server_makes_its_own_two_sizes():
    small, big = map(picture_in, photo_sizes(two_colours(4000, 3000)))

    assert (small.format, small.size) == ("JPEG", (192, 192))
    assert (big.format, big.size) == ("JPEG", (1200, 900))
    assert is_near(big.getpixel((600, 10)), BLUE)


def test_a_small_photo_is_never_made_bigger_and_a_very_thin_one_works():
    assert picture_in(photo_sizes(two_colours(300, 200))[1]).size == (300, 200)
    assert picture_in(photo_sizes(two_colours(6000, 2))[1]).size == (1200, 1)


@pytest.mark.parametrize("kind", ["JPEG", "PNG"])
def test_stock_17_nothing_else_of_the_file_is_kept(kind):
    details = Image.Exif()
    details[ExifTags.Base.Make] = "SecretPhone"
    details.get_ifd(ExifTags.IFD.GPSInfo)[ExifTags.GPS.GPSMapDatum] = "SecretPlace"
    more = {"comment": b"SecretNote"}
    if kind == "PNG":
        words = PngImagePlugin.PngInfo()
        words.add_text("Comment", "SecretNote")
        more = {"pnginfo": words}
    file = file_of(two_colours(), kind, exif=details, xmp=b"<x>SecretXmp</x>", **more)
    assert file.read().count(b"Secret") >= 3

    for made in photo_sizes(read_picture(file)):
        assert b"Secret" not in made
        assert not picture_in(made).getexif()
        # What a JPEG needs to say about itself, and no more.
        assert picture_in(made).info.keys() <= {"jfif", "jfif_version", "jfif_unit", "jfif_density"}


def test_the_clear_parts_of_a_picture_turn_white():
    _small, big = photo_sizes(Image.new("RGBA", (40, 30), (0, 0, 0, 0)))

    assert picture_in(big).getpixel((5, 5)) == (255, 255, 255)


# ---------------------------------------------------------------------------
# Saving


@pytest.fixture
def item(business):
    return ItemFactory(business=business)


def test_stock_17_a_photo_is_saved_with_its_new_item(business, branch, person):
    key = uuid.uuid7()
    boxes = {"name": "Ladle", "rent": Decimal("5"), "pieces": 0, "photo": two_colours()}
    category = CategoryFactory(business=business)

    for _ in range(2):
        add_item(business, branch, key, person, category=category, **boxes)

    # The same form sent twice adds one photo.
    photo = photos(business).get()
    assert photo.item_id == key
    assert (bytes(photo.small), bytes(photo.big)) == photo_sizes(two_colours())


def test_stock_23_a_new_photo_takes_the_place_of_the_old_at_a_new_address(business, item):
    old = ItemPhotoFactory(business=business, item=item)
    of_another = ItemPhotoFactory(business=business)

    set_photo(business, item.pk, two_colours(600, 400))

    new = photos(business).get(item=item)
    assert new.pk != old.pk
    # Only this item's old photo went.
    assert set(photos(business)) == {new, of_another}
    assert picture_in(new.big).size == (600, 400)


@pytest.mark.django_db(transaction=True)
def test_stock_23_two_photos_of_one_item_at_the_same_moment_leave_one():
    business = GodownFactory().business
    item = ItemFactory(business=business)

    answers = at_once(
        lambda: set_photo(business, item.pk, two_colours(600, 400)),
        lambda: set_photo(business, item.pk, two_colours(500, 400)),
    )

    assert answers == [None, None]
    assert photos(business).count() == 1


def test_an_item_of_another_business_gets_no_photo(business):
    theirs = ItemFactory()

    with pytest.raises(Http404):
        set_photo(business, theirs.pk, two_colours())

    assert not photos(theirs.business).exists()


# ---------------------------------------------------------------------------
# Reading


def test_stock_18_a_list_knows_the_address_of_each_photo_and_never_reads_one(
    business, branch, item
):
    photo = ItemPhotoFactory(business=business, item=item)
    ItemFactory(business=business, name="No photo here")

    with CaptureQueriesContext(
        connection,
    ) as queries:
        rows = [row.item for shelf in stock_list(business, branch).shelves for row in shelf.rows]
        found = [find_item(business, item.pk), *similar_items(business, item.name)]

    assert {row.pk: row.photo_key for row in [*rows, *found]}[item.pk] == photo.pk
    assert [row.photo_key for row in rows if row.pk != item.pk] == [None]
    said = " ".join(query["sql"] for query in queries)
    assert '"small"' not in said
    assert '"big"' not in said


def test_stock_18_each_size_is_read_by_the_photos_own_key(business, item):
    photo = ItemPhotoFactory(business=business, item=item)

    assert photo_bytes(business, photo.pk, "small") == bytes(photo.small)
    assert photo_bytes(business, photo.pk, "big") == bytes(photo.big)
    with pytest.raises(Http404):
        photo_bytes(business, item.pk, "small")
    with pytest.raises(Http404):
        photo_bytes(ItemPhotoFactory().business, photo.pk, "small")


# ---------------------------------------------------------------------------
# The pages


@pytest.fixture
def signed_in(client, business, branch):
    def sign_in(role=Role.OWNER):
        client.force_login(MembershipFactory(business=business, branch=branch, role=role).user)

    return sign_in


@pytest.fixture
def adds(client, business):
    """Sends the form of a new item, with this photo."""
    category = CategoryFactory(business=business)

    def send(photo=None, key=None, headers=None, **typed):
        boxes = {"name": "Ladle", "category": category.pk, "pieces": "4", "rent": "5"}
        boxes |= {"purchase_price": ""} | typed
        if photo is not None:
            photo.seek(0)
            boxes["photo"] = photo
        where = reverse("stock:new_item", args=[key or uuid.uuid7()])
        return client.post(where, boxes, headers=headers)

    return send


def notices(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def problem_in(html):
    """The words beside the photo's box, or None when they are hidden."""
    tag, said = re.search(
        r"(<p[^>]*data-photo-problem.*?>).*?<span>(.*?)</span>", html, re.S
    ).groups()
    return None if tag.endswith(" hidden>") else said


@pytest.mark.parametrize(("name", "size"), [("small_photo", (192, 192)), ("big_photo", (400, 300))])
def test_stock_18_the_phone_keeps_a_photo(client, signed_in, business, item, name, size):
    signed_in()
    photo = ItemPhotoFactory(business=business, item=item)

    answer = client.get(reverse(f"stock:{name}", args=[photo.pk]))

    assert answer["Content-Type"] == "image/jpeg"
    assert answer["X-Content-Type-Options"] == "nosniff"
    assert picture_in(answer.content).size == size
    assert "max-age=31536000" in answer["Cache-Control"]
    assert "private" in answer["Cache-Control"]
    assert "no-store" not in answer["Cache-Control"]
    # Not found is not kept: a photo could come there later.
    missing = client.get(reverse(f"stock:{name}", args=[uuid.uuid7()]))
    assert "no-store" in missing["Cache-Control"]


def test_stock_18_lists_show_the_small_one_and_the_items_box_the_big_one(
    client, signed_in, business, item
):
    signed_in()
    photo = ItemPhotoFactory(business=business, item=item)
    small, big = (f"/stock/photos/{photo.pk}/{size}/" for size in ("small", "big"))

    listed = client.get(LIST).text
    opened = client.get(reverse("stock:item", args=[item.pk])).text

    assert (small in listed, big in listed) == (True, False)
    assert (small in opened, big in opened) == (False, True)
    assert f'alt="Photo of {item.name}"' in opened


@pytest.mark.parametrize("role", [Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER])
def test_role_14_a_photo_is_added_from_the_items_box(client, signed_in, business, item, role):
    signed_in(role)
    where = reverse("stock:set_photo", args=[item.pk])

    answer = client.post(where, {"photo": photo_file()}, headers=IN_A_BOX)

    photo = photos(business).get(item=item)
    assert str(photo.pk) in answer.text
    assert "Photo saved. It shows in the stock list." in answer.text
    assert "Change the photo" in answer.text
    assert "stock-changed" in answer["HX-Trigger"]
    # With no script the item's page opens.
    assert client.post(where, {"photo": photo_file()}).url == f"/stock/{item.pk}/"


def test_role_14_the_accountant_sees_a_photo_and_changes_none(client, signed_in, business, item):
    signed_in(Role.ACCOUNTANT)

    opened = client.get(reverse("stock:item", args=[item.pk])).text
    refused = client.post(reverse("stock:set_photo", args=[item.pk]), {"photo": photo_file()})

    assert "The godown adds it." in opened
    assert 'type="file"' not in opened
    assert refused.status_code == 403
    assert not photos(business).exists()


@pytest.mark.parametrize(
    ("sent", "said"),
    [
        ({"photo": NO_PHOTO}, "This file is not a photo we can open. Choose a JPEG or PNG photo."),
        ({}, "Choose a photo."),
    ],
)
def test_stock_19_a_wrong_file_is_refused_in_the_items_box_and_the_photo_stays(
    client, signed_in, business, item, sent, said
):
    signed_in()
    before = ItemPhotoFactory(business=business, item=item)
    NO_PHOTO.seek(0)

    refused = client.post(reverse("stock:set_photo", args=[item.pk]), sent, headers=IN_A_BOX)

    assert refused.status_code == 422
    assert problem_in(refused.text) == said
    assert photos(business).get() == before


def test_stock_19_a_new_item_is_saved_with_its_photo(client, signed_in, adds, business):
    signed_in()

    adds(photo_file())

    item = Item.objects.for_business(business).get()
    assert photos(business).get().item_id == item.pk
    assert str(photos(business).get().pk) in client.get(LIST).text


def test_stock_19_a_wrong_file_is_refused_beside_its_box_and_the_next_tap_saves(
    signed_in, adds, business
):
    signed_in()
    key = uuid.uuid7()

    refused = adds(NO_PHOTO, key, headers=IN_A_BOX)

    assert refused.status_code == 422
    assert "This file is not a photo" in problem_in(refused.text)
    assert 'value="Ladle"' in refused.text
    assert "data-photo-lost" not in refused.text
    assert not Item.objects.for_business(business).exists()
    # Its box came back empty, so the item does not wait for its photo.
    adds(key=key)
    assert Item.objects.for_business(business).get().name == "Ladle"


def test_stock_19_a_good_photo_in_a_refused_form_is_asked_for_again(signed_in, adds):
    signed_in()

    refused = adds(photo_file(), rent="0")

    assert "Choose the photo again." in refused.text
    assert problem_in(refused.text) is None
    assert "data-photo-lost" not in adds(rent="0").text


def test_stock_1_the_same_form_with_its_photo_sent_twice_is_answered_as_saved(
    signed_in, adds, business
):
    signed_in()
    key, file = uuid.uuid7(), photo_file()

    answers = [adds(file, key), adds(file, key)]

    assert answers[0].url == answers[1].url
    assert notices(answers[1])[-1] == "Saved. Ladle is in the stock list."
    assert photos(business).count() == 1


@pytest.mark.parametrize(
    ("first", "second"),
    [(None, photo_file()), (photo_file(), None), (photo_file(), photo_file(300, 300))],
    ids=["added", "taken away", "another"],
)
def test_an_old_form_with_another_photo_says_nothing_new_was_saved(
    signed_in, adds, business, first, second
):
    signed_in()
    key = uuid.uuid7()
    adds(first, key)
    before = list(photos(business))

    answer = adds(second, key)

    assert "Nothing new was saved" in notices(answer)[-1]
    assert list(photos(business)) == before


def test_save_and_add_another_opens_with_an_empty_photo_box(signed_in, adds):
    signed_in()

    answer = adds(photo_file(), then="next", headers=IN_A_BOX)

    assert "Now the next one." in answer.text
    assert problem_in(answer.text) is None
    assert "data-photo-lost" not in answer.text
