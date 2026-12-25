"""Fills a database with a made-up business, to try the system with. For the developer's laptop,
staging and the pictures in the README, never for a real business.

    uv run python manage.py demo

Everything in it is invented, and is saved through the same services as the pages, so every rule
holds. Run again, it changes nothing that is there: it only makes new sign-in codes. The bookings
stand around the day of the first run, so after some days many loads are late: README.md says how
to begin again. They are in apps/bills/management/demo_bookings.py. The command is in bills, the
lowest app that may use everything it fills (ADR-0007).
"""

import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.formats import time_format
from django.views.decorators.debug import sensitive_variables
from PIL import Image, ImageDraw, ImageFont

from apps.bills.management.demo_work import make_bookings
from apps.businesses.models import Business
from apps.customers.models import Kind
from apps.customers.services import add_customer
from apps.stock.models import Category, Why
from apps.stock.services import add_item, change_count, edit_item, make_categories
from apps.users.models import Role
from apps.users.selectors import people_of, shown_code, signs_in_by_email
from apps.users.services import (
    add_user,
    make_phone_code,
    make_sign_in_code,
    save_business_details,
    set_up_business,
)

#: The made-up business is known by its key, never by its name: a real one may have the same name.
DEMO = uuid.UUID("019b0000-0000-7000-8000-000000000001")

NAME = "Sample Rentals"
OWNER = ("Ramesh", "ramesh@example.com")
PEOPLE = (
    ("Nisha", Role.ACCOUNTANT),
    ("Anjali", Role.OFFICE_STAFF),
    ("Sujith", Role.GODOWN_MANAGER),
)

DETAILS = {
    "name": NAME,
    "address": "12 Market Road\nSample Town 600001",
    "phone": "+919000000001",
    "second_phone": "+919000000002",
    "how_to_pay": "UPI: sample@bank",
    "estimate_note": "Broken or missing pieces are charged at their purchase price.",
    "bill_note": "Thank you. Please pay within 7 days.",
}

#: By category: each item with its pieces, its rent and its purchase price.
ITEMS = {
    "Counters": (
        ("Buffet counter, gold frame, 6 ft", 24, 700, 13000),
        ("Buffet counter, steel, 6 ft", 20, 600, 12000),
        ("Buffet counter, corner piece", 6, 600, 11000),
        ("Live counter with roof, 6 ft", 6, 1500, 24000),
        ("Tea and coffee counter, 4 ft", 6, 600, 9500),
        ("Welcome drink counter, round front", 4, 1200, 18000),
        ("Dessert counter, 3 steps", 4, 1000, 15000),
        ("Ice cream counter, wooden cart", 2, 1500, 22000),
        ("Folding table, 6 x 2 ft", 60, 100, 1800),
        ("Plate stand, 2 shelf", 8, 250, 4500),
    ),
    "Serving Vessels": (
        ("Chafing dish, steel, 8 litre", 60, 250, 3800),
        ("Chafing dish, gold, 8 litre", 40, 350, 5500),
        ("Chafing dish, round roll top, 6 litre", 24, 400, 7000),
        ("Soup warmer, 10 litre", 8, 300, 4800),
        ("Biriyani chembu, aluminium, 25 kg rice", 10, 500, 9000),
        ("Biriyani chembu, aluminium, 10 kg rice", 14, 300, 5000),
        ("Insulated food box, 20 litre", 20, 200, 3200),
        ("Serving bucket, steel, 5 litre", 80, 30, 450),
        ("Serving spoon, steel, long", 200, 10, 120),
        ("Rice tray, steel, oval, large", 60, 40, 600),
        ("Juice dispenser, 8 litre, single", 16, 300, 3500),
        ("Tea urn, steel, 20 litre", 8, 300, 5500),
        ("Water jug, steel, 2 litre", 100, 15, 300),
    ),
    "Cloths": (
        ("Table cloth, white, 6 ft table", 150, 40, 350),
        ("Table cloth, round, white, 5 ft table", 80, 60, 500),
        ("Counter frill, gold satin, 15 ft", 60, 100, 900),
        ("Counter frill, maroon satin, 15 ft", 40, 100, 900),
        ("Counter frill, white, 15 ft", 60, 90, 800),
        ("Table runner, kasavu border", 100, 30, 250),
        ("Chair cover, white", 500, 12, 120),
        ("Chair bow, gold", 500, 5, 40),
        ("Napkin, maroon, 18 inch", 400, 5, 50),
    ),
    "Premium": (
        ("Brass uruli, 12 inch", 20, 200, 3000),
        ("Brass uruli, 24 inch", 8, 600, 12000),
        ("Brass uruli, 36 inch", 2, 1500, 35000),
        ("Brass lamp (nilavilakku), 4 ft", 8, 700, 14000),
        ("Brass chafing dish, hanging lid, 8 litre", 12, 700, 9000),
        ("Brass para, large", 6, 400, 7500),
        ("Brass kindi", 20, 100, 1500),
        ("Nettipattam, showpiece, 4 ft", 3, 900, 12000),
        # Its purchase price is not known, so Stock asks for it (STOCK-16).
        ("Antique brass samovar", 3, 1000, None),
        ("Copper serving pot with lid, 5 litre", 24, 250, 3500),
    ),
}

#: How many days ago the business began and its items were added: before the first made-up booking,
#: which is of five months ago.
ADDED = 200
#: What happened to some items since then, each with how many days ago, so their boxes have a past
#: to show.
COUNT_CHANGES = (
    (41, "Serving spoon, steel, long", 50, Why.BOUGHT, "New box from the wholesaler"),
    (38, "Serving spoon, steel, long", 14, Why.LOST, ""),
    (36, "Napkin, maroon, 18 inch", 25, Why.BROKEN, "Stains that do not wash out"),
    (33, "Folding table, 6 x 2 ft", 2, Why.FOUND, "Behind the counters"),
)
#: New today, after every booking was made. So the bookings keep the rent they had (BOOK-7).
PRICE_CHANGES = (
    ("Tea urn, steel, 20 litre", {"rent": Decimal(350), "purchase_price": Decimal(5800)}),
    ("Chair cover, white", {"rent": Decimal(15)}),
)

#: The phone numbers are plainly made up. One customer has none yet, as after a hurried call.
CUSTOMERS = (
    ("Pearl Events", Kind.COMPANY, "+919000000011", "Sample Town"),
    ("Golden Fork Caterers", Kind.COMPANY, "+919000000012", "Hill Town"),
    ("Crescent Event Management", Kind.COMPANY, "+919000000013", "River Town"),
    ("Royal Feast Caterers", Kind.COMPANY, "+919000000014", "Sample Town"),
    ("Green Leaf Events", Kind.COMPANY, "", "Lake Town"),
    ("Meera", Kind.PARTY, "+919000000016", "Hill Town"),
)


class Command(BaseCommand):
    help = "Fills the database with a made-up business, and says how to sign in as each role."

    def add_arguments(self, parser):
        parser.add_argument(
            "--staging", action="store_true", help="This server is staging: it has no real data."
        )

    @sensitive_variables()
    def handle(self, *args, staging, **options):
        # The word of the person is not enough: the shells of the two servers look alike, and what
        # is filled in beside a real business is never deleted.
        if not settings.DEBUG and settings.SENTRY_ENVIRONMENT != "staging":
            raise CommandError(
                "This server does not say that it is staging (SENTRY_ENVIRONMENT), so it may be "
                "the server of a real business. Nothing was changed."
            )
        if not settings.DEBUG and not staging:
            raise CommandError("Nothing was changed. This is staging: add --staging.")
        business = Business.objects.filter(pk=DEMO).first()
        if business is None:
            try:
                business = make_demo()
            except ValidationError as refused:
                raise CommandError(" ".join(refused.messages)) from refused
            self.stdout.write(f"{business} is ready. Everything in it is made up.")
        else:
            self.stdout.write(
                f"{business} is here already. Nothing in it was changed. Its bookings stand around "
                "the day it was made. For new ones, on your own machine: `manage.py flush` empties "
                "the whole database, then run this command again."
            )
        self.stdout.write("\nTo sign in, open the app and type one of these codes:\n\n")
        codes = codes_of(business)
        for member, code, _record in codes:
            role, name = member.get_role_display(), member.user.shown_name()
            self.stdout.write(f"  {role:<16}{shown_code(code)}  {name}")
        ends = time_format(timezone.localtime(min(record.ends_at for *_, record in codes)))
        self.stdout.write(
            f"\nEach code works once, until {ends}. For new ones, run this command again."
        )


@transaction.atomic
def make_demo():
    """The whole made-up business, or nothing of it."""
    owner_name, owner_email = OWNER
    business = set_up_business(
        key=DEMO,
        name=NAME,
        branch_name="Main",
        godown_name="Main",
        owner_name=owner_name,
        owner_email=owner_email,
    )
    first = people_of(business).get()
    owner, branch = first.user, first.branch
    by_role = {Role.OWNER: owner}
    for name, role in PEOPLE:
        member, _made = add_user(business, branch, uuid.uuid7(), by=owner, name=name, role=role)
        by_role[role] = member.user
    now = timezone.now()
    # Before the first bill, or its paper has no address: it keeps the details of its day (PAPER-3).
    begun = now - timedelta(days=ADDED)
    details = DETAILS | {"logo": made_up_logo()}
    save_business_details(business, owner, changes=details, now=begun)
    make_categories(business)
    items = fill_the_stock(business, branch, by_role, now)
    for name, kind, phone, place in CUSTOMERS:
        add_customer(business, uuid.uuid7(), name=name, kind=kind, phone=phone, place=place)
    make_bookings(business, branch, by_role, now)
    for name, changes in PRICE_CHANGES:
        edit_item(business, items[name].pk, by_role[Role.ACCOUNTANT], changes=changes)
    return business


def fill_the_stock(business, branch, by_role, now):
    """The items by their name, with what happened to the count of some of them, each by a person
    whose role may do it."""
    categories = {one.name: one for one in Category.objects.for_business(business)}
    items = {}
    for category, rows in ITEMS.items():
        for name, pieces, rent, purchase_price in rows:
            items[name], _made = add_item(
                business,
                branch,
                uuid.uuid7(),
                by_role[Role.OWNER],
                name=name,
                category=categories[category],
                pieces=pieces,
                rent=Decimal(rent),
                purchase_price=None if purchase_price is None else Decimal(purchase_price),
                now=now - timedelta(days=ADDED),
            )
    for days_ago, name, pieces, why, note in COUNT_CHANGES:
        change_count(
            business,
            branch,
            uuid.uuid7(),
            by_role[Role.GODOWN_MANAGER],
            item=items[name],
            pieces=pieces,
            why=why,
            note=note,
            now=now - timedelta(days=days_ago),
        )
    return items


def made_up_logo():
    """A name on a clear ground, wide like most logos, so a paper shows how one stands on it. Drawn
    big: made smaller when it is saved, its round edge turns smooth."""
    logo = Image.new("RGBA", (1600, 480))
    draw = ImageDraw.Draw(logo)
    maroon, gold = (122, 31, 43), (201, 154, 46)
    draw.ellipse((20, 40, 420, 440), fill=maroon, outline=gold, width=20)
    draw.text((220, 240), "S", fill="white", font=ImageFont.load_default(260), anchor="mm")
    draw.text((480, 240), NAME, fill=maroon, font=ImageFont.load_default(160), anchor="lm")
    return logo


@sensitive_variables()
def codes_of(business):
    """A new code for everyone who may sign in, in the order of the roles: each person with their
    code and its record. Also for people added since, and with the roles as they are now."""
    people = people_of(business).filter(is_active=True)
    people = sorted(people, key=lambda member: Role.values.index(member.role))
    # An Owner who is turned on always stays (SIGN-38), and signs in with an email. No email
    # reaches a made-up one, so theirs is the code by phone (SIGN-14).
    owner = next(member.user for member in people if signs_in_by_email(member.role))
    codes = []
    for member in people:
        if signs_in_by_email(member.role):
            code, record = make_phone_code(member.user.email)
        else:
            code, record = make_sign_in_code(business, member.pk, uuid.uuid7(), by=owner)
        codes.append((member, code, record))
    return codes
