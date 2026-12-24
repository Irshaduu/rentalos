"""The customers in a real browser (docs/rules/bookings.md, Customers): one is found as a person
types, added in a box, and led to by a phone number that is typed again."""

from django.urls import reverse
from playwright.sync_api import expect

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
