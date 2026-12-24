"""Shared by the browser tests (ADR-0025). They run on their own: uv run pytest tests/e2e.

pytest-playwright gives each test a browser with nothing in it, and its page. pytest-django's
live server is the real site, in a thread of this run. It needs real commits, so every table is
emptied after each test, which is slow: a few tests, each with a whole story.
"""

import contextlib
import os
import time
from decimal import Decimal

import pytest
from django.conf import settings
from django.contrib.staticfiles.handlers import StaticFilesHandlerMixin
from django.core.signals import request_finished, request_started
from django.test import Client
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import expect

from apps.bookings.tests.conftest import Office
from apps.businesses.tests.factories import BusinessFactory
from apps.users.tests.factories import MembershipFactory

# While a browser is open, Playwright keeps an event loop in this thread, and Django then refuses
# every query here. Nothing async runs: the loop waits while a test's own code runs, and the site
# answers in its own thread. Only the browser tests load this file, so every other test keeps
# Django's guard.
os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"

# How long a check waits for what it looks for. Playwright's own 5 seconds are too short when a
# laptop builds something else beside the tests. A check that passes never waits longer.
expect.set_options(timeout=10_000)

LAPTOP = {"viewport": {"width": 1280, "height": 720}}

#: What htmx works on, and does not listen to yet.
NOT_HEARD_YET = ":is([hx-get], [hx-post]):not([data-htmx-powered])"


@pytest.fixture(scope="session", autouse=True)
def files_are_kept():
    """The browser keeps every static file for good, as a server tells it to (ADR-0026). One that
    asks for each file again at every page is slower, and then a page in Safari's engine now and
    then never says that it is loaded."""
    plain = StaticFilesHandlerMixin.serve

    def serve(handler, request):
        answer = plain(handler, request)
        answer["Cache-Control"] = "max-age=315360000, public, immutable"
        return answer

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(StaticFilesHandlerMixin, "serve", serve)
        yield


@pytest.fixture(autouse=True)
def every_ask_is_answered(transactional_db):
    """A test can end while the site still answers its page, like a list that asks for itself again.
    The tables are emptied then, and now and then PostgreSQL stopped one of the two (a deadlock).
    So this waits for the answer first: the browser is closed by then, and nothing new comes."""
    under_way = []

    def begins(**about):
        under_way.append(about)

    def is_over(**about):
        under_way.pop()

    request_started.connect(begins)
    request_finished.connect(is_over)
    yield
    end = time.monotonic() + 10
    while under_way and time.monotonic() < end:
        time.sleep(0.02)
    request_started.disconnect(begins)
    request_finished.disconnect(is_over)


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args, browser_name, playwright, live_server):
    """Safari's engine is an iPhone, and Chrome's a laptop (docs/DESIGN.md, Devices)."""
    device = playwright.devices["iPhone 17"] if browser_name == "webkit" else LAPTOP
    return {
        **browser_context_args,
        **device,
        "base_url": live_server.url,
        "locale": "en-IN",
        "timezone_id": "Asia/Kolkata",
    }


@pytest.fixture
def business():
    return BusinessFactory()


@pytest.fixture
def owner(business):
    """The membership of the business's Owner."""
    return MembershipFactory(owner=True, business=business, user__first_name="Anjali")


@pytest.fixture
def office(owner):
    """Makes items and bookings in the Owner's branch."""
    return Office(branch=owner.branch)


@pytest.fixture
def dish(office):
    return office.item(10, name="Chafing dish", rent=Decimal("180.00"))


@pytest.fixture
def sign_in(live_server):
    """Signs a browser in as this person with a real session, and no sign-in page."""

    def into(context, user):
        client = Client()
        client.force_login(user)
        name = settings.SESSION_COOKIE_NAME
        cookie = {"name": name, "value": client.cookies[name].value, "url": live_server.url}
        context.add_cookies([cookie])

    return into


@pytest.fixture
def owners_page(page, sign_in, owner):
    """A page with the Owner signed in."""
    sign_in(page.context, owner.user)
    return page


@pytest.fixture
def plain_page(new_context, sign_in, owner):
    """A page of a browser that runs no JavaScript, with the Owner signed in."""
    context = new_context(java_script_enabled=False)
    sign_in(context, owner.user)
    return context.new_page()


@pytest.fixture
def listening():
    """Waits until htmx listens to a box, and gives the box back. For a test that types in a box
    which asks the server while a person types.

    htmx puts a box on the page, waits a moment, and only then listens to it. No person is that
    quick, but a test is, and what it types in that moment is never heard. A tap needs no such
    wait: Playwright makes it only when the box stands still."""

    def wait_for(box):
        expect(box).to_be_visible()
        expect(box.locator(NOT_HEARD_YET)).to_have_count(0)
        return box

    return wait_for


@pytest.fixture
def watching():
    """Watches a page, and gives a wait: until every ask of it has its answer, and no new one came
    for a second. So an ask that waits until a person stops typing is over too.

    Not wait_for_load_state("networkidle"): that is about the page's own load. Once it was quiet
    after its load, Playwright gives an answer at once, whatever is under way."""

    def watch(page):
        under_way = set()
        since = time.monotonic()

        def goes(request):
            under_way.add(request)

        def is_over(request):
            nonlocal since
            under_way.discard(request)
            since = time.monotonic()

        page.on("request", goes)
        page.on("requestfinished", is_over)
        page.on("requestfailed", is_over)

        def until_quiet():
            nonlocal since
            since = time.monotonic()
            while under_way or time.monotonic() - since < 1:
                page.wait_for_timeout(50)

        return until_quiet

    return watch


@pytest.fixture
def send_twice():
    """Sends a form with its button, and tries twice more while the first send is on its way, as
    on a slow network. The busy button lets only the first one go (SIGN-24). Gives back every send
    of the page, a list that goes on growing.

    - Two taps at one moment prove nothing: the browser makes one send of them. So the first send
      is held, until both tries are done.
    - While a send is held, Playwright cannot ask the page anything. So the tries use only the
      keyboard and the mouse.
    - The first send is Enter: in Safari's engine a tap takes the keyboard off the button, and
      the second Enter would miss it.
    - htmx keeps a second send of its form until the first answer is there, so it is not seen here
      while the first one is held. A test of such a form counts the list after the answer."""

    def twice(page, button):
        held, sent = [], []

        def hold(route):
            if route.request.method == "POST":
                held.append(route)
            else:
                route.fallback()

        page.on(
            "request", lambda request: sent.append(request) if request.method == "POST" else None
        )
        page.route("**/*", hold)
        box = button.bounding_box()
        button.focus()
        with page.expect_request(lambda request: request.method == "POST"):
            page.keyboard.press("Enter")
        page.keyboard.press("Enter")
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        # A second send would be here at once. A second of waiting makes sure that none came.
        page.wait_for_timeout(1000)
        sends = len(held)
        if sends == 1:
            held[0].continue_()
        else:
            # None reaches the site after the test. The browser may have dropped one itself.
            for route in held:
                with contextlib.suppress(BrowserError):
                    route.abort()
        page.unroute("**/*", hold)
        assert sends == 1, f"{sends} sends went out."
        return sent

    return twice
