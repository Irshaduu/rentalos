"""The size limit of a page (docs/DESIGN.md, Principles): what a phone loads the first time it opens
one, when it has kept nothing yet. On a weak signal every kilobyte is time.

In Chrome's engine only: the files are the same in both."""

import gzip
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from test_booking_journey import PHONE

from apps.stock.tests.factories import CategoryFactory

#: The heaviest page had 99 KB in 17 files when this was set (2026-12-25), and a paper 143 KB,
#: because it brings the font of its file. So only a real change passes the limit: a new font, a
#: library, a picture in every row. Such a change makes the page lighter again, or raises the limit
#: and says why in its pull request.
MOST_KB = 130
MOST_KB_OF_A_PAPER = 180
MOST_FILES = 20


@pytest.fixture
def busy_days(office):
    """A stock of 100 items, and 20 events in the next days. Gives one of the bookings."""
    shelves = [CategoryFactory(business=office.business) for _ in range(4)]
    items = [
        office.item(500, name=f"Chafing dish {n}", rent=Decimal(180), category=shelves[n % 4])
        for n in range(100)
    ]
    today = timezone.localdate()
    return [
        office.booked(
            dict.fromkeys(items[n : n + 10], 12),
            first_day=today + timedelta(days=n % 10 + 1),
            now=timezone.now(),
        )
        for n in range(20)
    ][-1]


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
def test_no_page_is_heavier_than_the_limit(new_context, sign_in, owner, busy_days, watching):
    pages = [
        reverse("home:home"),
        reverse("home:availability"),
        reverse("home:overview"),
        reverse("bookings:bookings"),
        reverse("bookings:booking", args=[busy_days.pk]),
        reverse("bookings:new_estimate", args=[uuid.uuid7()]),
        reverse("bills:accounts"),
        reverse("godown:godown"),
        reverse("stock:stock"),
    ]
    limits = dict.fromkeys(pages, MOST_KB) | {
        reverse("godown:loading_sheet", args=[busy_days.pk]): MOST_KB_OF_A_PAPER
    }
    too_heavy = {}
    for address, most in limits.items():
        # A browser of its own, so nothing is kept from the page before.
        context = new_context()
        sign_in(context, owner.user)
        page = context.new_page()
        page.set_viewport_size(PHONE)
        files = files_of(page, address, watching)
        print(f"{address}: {sum(files.values()):.0f} KB in {len(files)} files")
        context.close()
        if sum(files.values()) > most or len(files) > MOST_FILES:
            too_heavy[address] = {url: round(size, 1) for url, size in files.items()}

    assert too_heavy == {}
