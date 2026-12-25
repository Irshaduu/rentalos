"""The customers in a real browser (docs/rules/bookings.md, Customers): one is found as a person
types, added in a box, and led to by a phone number that is typed again."""

import uuid

from django.urls import reverse
from playwright.sync_api import expect

from apps.bookings.tests.factories import BookingFactory
from apps.customers.models import Customer
from apps.customers.tests.factories import CustomerFactory


def test_a_customer_is_found_added_and_never_added_twice(owners_page, business, send_twice):
    page = owners_page
    CustomerFactory(business=business, name="Pearl Events", phone="+919000000001")
    CustomerFactory(business=business, name="Grand Weddings")
    page.goto(reverse("bookings:customers"))
    search = page.get_by_role("searchbox")
    rows = page.locator(".ledger__row")
    expect(rows).to_have_count(2)

    search.press_sequentially("90000-00001")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Pearl Events")
    expect(page.get_by_role("status")).to_have_text("Showing 1 of 2 customers.")
    expect(search).to_be_focused()
    page.get_by_role("link", name="Clear the search").click()
    expect(rows).to_have_count(2)

    # The number of a customer who is there already leads to them.
    page.get_by_role("link", name="Add customer").click()
    box = page.get_by_role("dialog", name="Add a customer")
    box.get_by_label("Name").fill("Pearl")
    box.get_by_label("Phone").fill("+91 90000 00001")
    box.get_by_role("button", name="Save customer").click()
    expect(box.locator(".field__error")).to_contain_text("Pearl Events, Sample Town has this")
    expect(box.get_by_label("Phone")).to_be_focused()
    box.get_by_role("link", name="Open this customer").click()
    expect(page.get_by_role("heading", name="Pearl Events")).to_be_visible()

    # A new one, with two more taps while the first is on its way.
    page.goto(reverse("bookings:customers"))
    page.get_by_role("link", name="Add customer").click()
    box.get_by_label("Name").fill("Sample Caterers")
    box.get_by_text("Direct party", exact=True).click()
    sent = send_twice(page, box.get_by_role("button", name="Save customer"))
    expect(page.get_by_role("heading", name="Sample Caterers")).to_be_visible()
    expect(page.get_by_text("Saved. Sample Caterers is in your customers.")).to_be_visible()
    assert len(sent) == 1
    assert Customer.objects.for_business(business).count() == 3

    # Editing opens over the page, and comes back to it.
    # The page after a save is a new one. Until htmx runs there, Edit is a plain link to the box.
    page.wait_for_load_state()
    page.get_by_role("link", name="Edit").click()
    box = page.get_by_role("dialog", name="Edit the customer")
    box.get_by_label("Phone").fill("90000 00002")
    box.get_by_role("button", name="Save the changes").click()
    expect(page.get_by_text("Saved. Sample Caterers is changed.")).to_be_visible()
    expect(page.get_by_text("90000 00002")).to_be_visible()
    expect(page.get_by_role("link", name="Call")).to_have_attribute("href", "tel:+919000000002")


def test_the_two_kinds_of_customer_stand_on_one_line_on_the_narrowest_phone(owners_page):
    page = owners_page
    page.set_viewport_size({"width": 320, "height": 800})
    for address, opener in (
        (reverse("bookings:customers"), page.get_by_role("link", name="Add customer")),
        (
            reverse("bookings:new_estimate", args=[uuid.uuid7()]),
            page.get_by_role("button", name="Add a customer"),
        ),
    ):
        page.goto(address)
        opener.click()
        kinds = page.locator(".choices__one", has=page.locator("[name$=kind]"))
        expect(kinds).to_have_count(2)
        expect(kinds.first).to_be_visible()
        tops = kinds.evaluate_all("all => all.map((one) => one.getBoundingClientRect().top)")
        # The box may still slide in: the first is measured a moment before the second.
        assert abs(tops[0] - tops[1]) < 1, address


def test_a_customer_typed_twice_is_put_together_with_the_right_one(
    owners_page, business, owner, listening
):
    page = owners_page
    pearl = CustomerFactory(business=business, name="Pearl Events", phone="+919000000001")
    CustomerFactory(business=business, name="Grand Weddings")
    twice = CustomerFactory(business=business, name="Perl Events", place="", phone="")
    BookingFactory(branch=owner.branch, customer=twice, event="Nikah")
    page.goto(reverse("bookings:customer", args=[twice.pk]))
    expect(page.get_by_role("link", name="Nikah Sample Town")).to_be_visible()

    page.get_by_role("link", name="This customer was typed twice").click()
    box = listening(page.get_by_role("dialog", name="Put together"))
    # The one with nearly the same name is there already, and any other by typing.
    choices = box.locator(".choice-card")
    expect(choices).to_have_count(1)
    expect(choices).to_contain_text("Pearl Events")
    box.get_by_role("button", name="Put together").click()
    expect(box.locator(".field__error")).to_have_text("Pick the right one.")
    listening(box)
    box.get_by_role("searchbox").press_sequentially("90000 00001")
    expect(choices).to_have_count(1)
    expect(choices).to_contain_text("Pearl Events")
    choices.click()
    # One more look at another name does not lose the pick.
    search = box.get_by_role("searchbox")
    search.fill("")
    search.press_sequentially("grand")
    expect(choices).to_have_count(2)
    expect(choices.first).to_contain_text("Pearl Events")
    expect(choices.first.get_by_role("radio")).to_be_checked()
    box.get_by_role("button", name="Put together").click()

    expect(page.get_by_role("heading", name="Pearl Events")).to_be_visible()
    expect(page.get_by_text("Put together. Every booking of both is here now.")).to_be_visible()
    expect(page.get_by_role("link", name="Nikah Sample Town")).to_be_visible()
    twice.refresh_from_db()
    assert twice.right_one == pearl
