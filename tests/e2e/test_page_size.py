"""The size limits of a page (docs/DESIGN.md, Principles): what a phone loads the first time it
opens one, when it has kept nothing yet. On a weak signal every kilobyte is time.

In Chrome's engine only: the files are the same in both."""

import gzip
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from test_booking_journey import PHONE

from apps.bills.tests.conftest import Till
from apps.bills.tests.factories import PaymentFactory
from apps.stock.services import photo_sizes
from apps.stock.tests.factories import CategoryFactory, ItemPhotoFactory
from apps.users.tests.factories import BusinessDetailsFactory

#: The heaviest page had 101 KB in 17 files when this was set (2026-12-25), and a paper 143 KB,
#: because it brings the font of its file. So only a real change passes the limit: a new font, a
#: library, a script for each row. Such a change makes the page lighter again, or raises the limit
#: and says why in its pull request.
MOST_KB = 130
MOST_KB_OF_A_PAPER = 180
MOST_FILES = 20
#: The photos of the items are beside those limits: the words never wait for them, a list asks only
#: for the ones near the screen, and the phone keeps each one (STOCK-18). A list of 100 items
#: brought 45 of them when this was set, 375 KB. All 100 would pass the limit, and so would photos
#: that are much bigger.
MOST_KB_OF_PHOTOS = 500


@pytest.fixture
def till(owner):
    BusinessDetailsFactory(business=owner.business)
    return Till(branch=owner.branch)


@pytest.fixture
def items(till):
    """100 items, each with a photo that is as big as a real one: with many small details."""
    details = Image.effect_noise((60, 45), 60).resize((1600, 1200), Image.Resampling.BICUBIC)
    small, big = photo_sizes(details.convert("RGB"))
    shelves = [CategoryFactory(business=till.business) for _ in range(4)]
    items = [
        till.item(500, name=f"Chafing dish {n}", rent=Decimal(180), category=shelves[n % 4])
        for n in range(100)
    ]
    for item in items:
        ItemPhotoFactory(business=till.business, item=item, small=small, big=big)
    return items


@pytest.fixture
def busy_days(till, items):
    """20 events in the next days, and one booking in each state that has a page of its own."""
    now, today = timezone.now(), timezone.localdate()

    def ten_lines(first, day, **more):
        pieces = dict.fromkeys(items[first : first + 10], 12)
        return till.make(pieces, first_day=today + timedelta(days=day), now=now, **more)

    def back(first):
        booking = ten_lines(first, 1, booked=True)
        till.leaves(booking, now=now)
        till.counted(booking, {items[first].name: (10, 1)}, now=now)
        return till.saved(booking)

    for n in range(20):
        booked = ten_lines(n, n % 10 + 1, booked=True)
    out = ten_lines(30, 1, booked=True)
    till.leaves(out, now=now)
    billed = back(50)
    PaymentFactory(branch=till.branch, booking=billed)
    till.bill(billed, now=now)
    return {
        "estimate": ten_lines(20, 5),
        "booked": booked,
        "out": out,
        "back": back(40),
        "billed": billed,
    }


def files_of(page, address, watching):
    """Each file that this page brings, with its size in KB as it is sent. The host compresses them
    (ADR-0026), and the server of the tests does not."""
    answers = []
    page.on("response", lambda answer: answers.append(answer))
    until_quiet = watching(page)
    page.goto(address)
    until_quiet()
    assert [answer.url for answer in answers if answer.status != 200] == []
    return {answer.url: len(gzip.compress(answer.body())) / 1024 for answer in answers}


@pytest.mark.only_browser("chromium")
def test_no_page_is_heavier_than_the_limit(new_context, sign_in, owner, items, busy_days, watching):
    """Every page, and an item's box with its big photo. The other boxes bring no file that the
    page under them has not brought."""

    def of(state, name):
        return reverse(name, args=[busy_days[state].pk])

    pages = [
        reverse("home:home"),
        reverse("home:availability"),
        reverse("home:overview"),
        reverse("bookings:bookings"),
        of("booked", "bookings:booking"),
        of("back", "bookings:booking"),
        of("booked", "bookings:edit"),
        reverse("bookings:new_estimate", args=[uuid.uuid7()]),
        reverse("bookings:customers"),
        reverse("bookings:customer", args=[busy_days["booked"].customer_id]),
        reverse("bills:accounts"),
        reverse("bills:payments"),
        of("back", "bills:final_bill"),
        reverse("godown:godown"),
        of("out", "godown:return_check"),
        reverse("stock:stock"),
        reverse("stock:item", args=[items[0].pk]),
        reverse("users:users"),
        reverse("users:business_details"),
    ]
    papers = [
        of("estimate", "bookings:estimate_paper"),
        of("booked", "godown:loading_sheet"),
        of("out", "godown:delivery_list"),
        of("back", "godown:damage_bill"),
        of("billed", "bills:final_bill"),
    ]
    limits = dict.fromkeys(pages, MOST_KB) | dict.fromkeys(papers, MOST_KB_OF_A_PAPER)
    too_heavy = {}
    for address, most in limits.items():
        # A browser of its own, so nothing is kept from the page before.
        context = new_context()
        sign_in(context, owner.user)
        page = context.new_page()
        page.set_viewport_size(PHONE)
        files = files_of(page, address, watching)
        context.close()
        photos = {url: size for url, size in files.items() if "/photos/" in url}
        others = {url: size for url, size in files.items() if url not in photos}
        kb, kb_of_photos = sum(others.values()), sum(photos.values())
        print(f"{address}: {kb:.0f} KB, {len(others)} files; {kb_of_photos:.0f} KB, {len(photos)}")
        if kb > most or len(others) > MOST_FILES or kb_of_photos > MOST_KB_OF_PHOTOS:
            too_heavy[address] = {url: round(size, 1) for url, size in files.items()}

    assert too_heavy == {}
