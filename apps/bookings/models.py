"""Estimates and bookings, with their lines, their follow-ups and every change to them, and where
events happen.

The rules: docs/rules/bookings.md. An estimate and its booking are one record (BOOK-1). What a
booking holds is no column here: it is worked out from these rows (holds.py, ADR-0021).
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.businesses.constraints import SameBranch, SameBusiness
from apps.businesses.models import BranchModel, BusinessModel, WrittenOnce
from apps.core.money import MoneyField
from apps.core.phones import PhoneField, in_kept_form
from apps.core.text import one_spelling
from apps.customers.models import Customer
from apps.stock.models import Item

#: A Google Maps link (VENUE-3): what Share gives on a phone, or the address in a browser. Python
#: and PostgreSQL both read this one line. Google has pages beside its maps that send people on to
#: any site, like /url. So a link never goes there: not on the maps' own host, and not by a step up,
#: which a browser also reads in "\\.." and "%2e%2e".
MAP_LINK = (
    r"^https://(?!.*[/\\](\.|%2[eE]){2})("
    r"maps\.app\.goo\.gl/|goo\.gl/maps/|maps\.google\.(com|co\.in)/(maps[/?]|\?)|"
    r"(www\.)?google\.(com|co\.in)/maps[/?]"
    r")[!-~]+\Z"
)
NOT_A_MAP_LINK = _("Paste a Google Maps link. In Google Maps, open the place and press Share.")

VENUE_TAKEN = _("This venue is saved already.")


class Venue(BusinessModel):
    """A hall, a place, or a customer's own home: saved once, and picked after (VENUE-1).

    A home belongs to its customer, and is offered on their bookings only (VENUE-2). So two homes
    with the same name in one town never share a map link.
    """

    name = models.CharField(_("name"), max_length=100)
    town = models.CharField(_("town"), max_length=100)
    # Only on a customer's own home.
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("customer"),
    )
    map_link = models.CharField(
        _("map link"),
        max_length=1000,
        blank=True,
        validators=[RegexValidator(MAP_LINK, NOT_A_MAP_LINK)],
    )

    class Meta(BusinessModel.Meta):
        verbose_name = _("venue")
        verbose_name_plural = _("venues")
        constraints = [
            *BusinessModel.Meta.constraints,
            SameBusiness("customer", name="bookings_venue_customer_same_business"),
            models.UniqueConstraint(
                one_spelling("name"),
                one_spelling("town"),
                "business",
                condition=Q(customer__isnull=True),
                name="bookings_venue_once",
                violation_error_message=VENUE_TAKEN,
            ),
            models.UniqueConstraint(
                one_spelling("name"),
                one_spelling("town"),
                "customer",
                condition=Q(customer__isnull=False),
                name="bookings_venue_home_once",
                violation_error_message=VENUE_TAKEN,
            ),
            models.CheckConstraint(
                condition=Q(map_link="") | Q(map_link__regex=MAP_LINK),
                name="bookings_venue_map_link_is_google_maps",
                violation_error_message=NOT_A_MAP_LINK,
            ),
        ]

    def __str__(self):
        return f"{self.name}, {self.town}"


# ---------------------------------------------------------------------------
# A booking


class BookingCounter(BranchModel):
    """The last number given to a booking in a branch (BOOK-1). A row, and never a sequence of
    PostgreSQL: that one skips a number when a save fails."""

    last_number = models.PositiveIntegerField(_("last number"), default=1000)

    class Meta(BranchModel.Meta):
        verbose_name = _("booking counter")
        verbose_name_plural = _("booking counters")
        constraints = [
            *BranchModel.Meta.constraints,
            models.UniqueConstraint(fields=["branch"], name="bookings_bookingcounter_one_each"),
        ]

    def __str__(self):
        return str(self.last_number)


class Status(models.TextChoices):
    """Where a booking is (BOOK-2). Not back yet, Balance due and Paid are worked out."""

    ESTIMATE = "estimate", _("Estimate")
    BOOKED = "booked", _("Booked")
    OUT = "out", _("Out")
    BACK = "back", _("Back")
    BILLED = "billed", _("Billed")
    CANCELLED = "cancelled", _("Cancelled")


#: A booking in one of these holds its pieces (AVAIL-2, AVAIL-3).
HOLDING = (Status.BOOKED, Status.OUT)

SETUP_FIRST = _("The setup must be after the loading.")
BACK_LAST = _("The time back must be after the setup.")
LAST_DAY_LAST = _("The last day cannot be before the first one.")
LOAD_BY_THE_EVENT = _("The loading must be before the event, or on its first day.")
BACK_AFTER_THE_EVENT = _("The time back must be on the last day of the event, or after it.")
VENUE_NEEDED = _("A booking needs its venue.")


def _day_of(column):
    """The day of a time, in India."""
    return TruncDate(column, tzinfo=ZoneInfo(settings.TIME_ZONE))


class Booking(BranchModel):
    """An estimate, and the booking it becomes: one record with one number, from the first
    estimate to the final bill (BOOK-1). Never deleted: a cancelled one is kept."""

    number = models.PositiveIntegerField(_("number"))
    status = models.CharField(_("status"), max_length=20, choices=Status)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="+", verbose_name=_("customer")
    )
    event = models.CharField(_("event"), max_length=100)
    first_day = models.DateField(_("event date"))
    # The same day, unless the event goes on for several (BOOK-6).
    last_day = models.DateField(_("last day of the event"))
    # The venue can wait until it is booked (BOOK-3).
    venue = models.ForeignKey(
        Venue,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("venue"),
    )
    loading_at = models.DateTimeField(_("loading"))
    setup_at = models.DateTimeField(_("setup"))
    back_at = models.DateTimeField(_("back, expected"))
    # None of the rest is needed to save (BOOK-19).
    site_manager = models.CharField(_("site manager"), max_length=100, blank=True)
    service_staff = models.PositiveSmallIntegerField(_("service staff needed"), default=0)
    contact_name = models.CharField(_("contact at the venue"), max_length=100, blank=True)
    contact_phone = PhoneField(_("phone of the contact"), blank=True)
    note = models.CharField(_("note"), max_length=500, blank=True)
    # Printed on the Loading Sheet, which is all that the site manager has (PAPER-11).
    for_godown = models.CharField(
        _("for the godown"), max_length=200, blank=True, default="", db_default=""
    )
    # The day the estimate went to the customer (BOOK-11).
    sent_on = models.DateField(_("sent on"), null=True, blank=True)

    said_beside = (
        (SETUP_FIRST, "setup_at"),
        (BACK_LAST, "back_at"),
        (LAST_DAY_LAST, "last_day"),
        (LOAD_BY_THE_EVENT, "loading_at"),
        (BACK_AFTER_THE_EVENT, "back_at"),
        (VENUE_NEEDED, "venue"),
    )

    class Meta(BranchModel.Meta):
        verbose_name = _("booking")
        verbose_name_plural = _("bookings")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("customer", name="bookings_booking_customer_same_business"),
            SameBusiness("venue", name="bookings_booking_venue_same_business"),
            # So a record of this branch can be held to its own bookings (SameBranch).
            models.UniqueConstraint(fields=["branch", "id"], name="bookings_booking_branch_id"),
            models.UniqueConstraint(
                fields=["branch", "number"], name="bookings_booking_number_once"
            ),
            models.CheckConstraint(
                condition=Q(status__in=Status.values), name="bookings_booking_status_known"
            ),
            # BOOK-5, and BOOK-6 for the days.
            models.CheckConstraint(
                condition=Q(setup_at__gt=F("loading_at")),
                name="bookings_booking_setup_after_loading",
                violation_error_message=SETUP_FIRST,
            ),
            models.CheckConstraint(
                condition=Q(back_at__gt=F("setup_at")),
                name="bookings_booking_back_after_setup",
                violation_error_message=BACK_LAST,
            ),
            models.CheckConstraint(
                condition=Q(last_day__gte=F("first_day")),
                name="bookings_booking_days_in_order",
                violation_error_message=LAST_DAY_LAST,
            ),
            models.CheckConstraint(
                condition=Q(first_day__gte=_day_of("loading_at")),
                name="bookings_booking_loads_by_the_event",
                violation_error_message=LOAD_BY_THE_EVENT,
            ),
            models.CheckConstraint(
                condition=Q(last_day__lte=_day_of("back_at")),
                name="bookings_booking_back_after_the_event",
                violation_error_message=BACK_AFTER_THE_EVENT,
            ),
            # BOOK-12. An estimate can be cancelled before it has one.
            models.CheckConstraint(
                condition=Q(status__in=[Status.ESTIMATE, Status.CANCELLED])
                | Q(venue__isnull=False),
                name="bookings_booking_booked_with_venue",
                violation_error_message=VENUE_NEEDED,
            ),
            models.CheckConstraint(
                condition=in_kept_form("contact_phone"),
                name="bookings_booking_contact_phone_kept_form",
            ),
        ]

    def __str__(self):
        return f"{self.get_status_display()} {self.number}"

    def date_has_passed(self, now):
        """Whether the event has begun on an earlier day. An estimate is then Date passed, and is
        booked no more (BOOK-12, FOLLOW-5)."""
        return self.first_day < timezone.localdate(now)

    @property
    def can_be_cancelled(self):
        """Until it has gone Out (BOOK-20)."""
        return self.status in (Status.ESTIMATE, Status.BOOKED)

    def days_late(self, now):
        """How many days the load is late: not marked Out since the day it was due to leave, or
        not counted since the day it was due back (GODOWN-2). 0 when it is not late."""
        due = {Status.BOOKED: self.loading_at, Status.OUT: self.back_at}.get(self.status)
        if due is None:
            return 0
        return max((timezone.localdate(now) - timezone.localdate(due)).days, 0)


class BookingLine(BranchModel):
    """The pieces of one item on a booking (BOOK-7). One taken off stays, with 0 pieces, and shows
    nowhere (BOOK-18)."""

    # The rule of one line for each item has an index, which also finds the lines of a booking.
    booking = models.ForeignKey(
        Booking,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
        verbose_name=_("booking"),
    )
    item = models.ForeignKey(
        Item, on_delete=models.PROTECT, related_name="+", verbose_name=_("item")
    )
    pieces = models.PositiveIntegerField(_("pieces"))
    # How many of them have left the godown. The rest wait for a second trip (AVAIL-9).
    pieces_out = models.PositiveIntegerField(_("pieces out"), default=0)
    # Copied from the item when it is added, so a later rent never changes it (STOCK-13).
    rent = MoneyField(_("rent"))

    class Meta(BranchModel.Meta):
        verbose_name = _("booking line")
        verbose_name_plural = _("booking lines")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("booking", name="bookings_bookingline_booking_same_business"),
            SameBranch("booking", name="bookings_bookingline_booking_same_branch"),
            SameBusiness("item", name="bookings_bookingline_item_same_business"),
            # So a line of an Out can be held to the lines of its own branch (SameBranch).
            models.UniqueConstraint(fields=["branch", "id"], name="bookings_bookingline_branch_id"),
            models.UniqueConstraint(
                fields=["booking", "item"], name="bookings_bookingline_item_once"
            ),
            models.CheckConstraint(
                condition=Q(pieces_out__lte=F("pieces")),
                name="bookings_bookingline_out_of_its_pieces",
            ),
            models.CheckConstraint(
                condition=Q(rent__gt=0), name="bookings_bookingline_rent_above_zero"
            ),
        ]

    def __str__(self):
        return f"{self.pieces} {self.item}"

    @property
    def amount(self):
        return self.pieces * self.rent

    @property
    def waiting(self):
        """How many of its pieces have not left the godown."""
        return self.pieces - self.pieces_out


class BorrowedItem(BranchModel):
    """An item taken from another event group for one booking (BORROW-1). It is never stock
    (BORROW-2). One taken off stays, with 0 pieces, like any line (BOOK-18)."""

    booking = models.ForeignKey(
        Booking, on_delete=models.PROTECT, related_name="+", verbose_name=_("booking")
    )
    name = models.CharField(_("name"), max_length=100)
    lender = models.CharField(_("whose it is"), max_length=100)
    pieces = models.PositiveIntegerField(_("pieces"))
    # As on a line: the rest wait for a second trip.
    pieces_out = models.PositiveIntegerField(_("pieces out"), default=0)
    # Both for one piece, like an item's rent. An empty cost is not known yet.
    rent = MoneyField(_("rent"))
    cost = MoneyField(_("cost to us"), null=True, blank=True, allow_zero=True)

    class Meta(BranchModel.Meta):
        verbose_name = _("borrowed item")
        verbose_name_plural = _("borrowed items")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("booking", name="bookings_borroweditem_booking_same_business"),
            SameBranch("booking", name="bookings_borroweditem_booking_same_branch"),
            # So a change of this booking can be held to its own borrowed items (SameBranch).
            models.UniqueConstraint(
                fields=["branch", "id"], name="bookings_borroweditem_branch_id"
            ),
            models.CheckConstraint(
                condition=Q(pieces_out__lte=F("pieces")),
                name="bookings_borroweditem_out_of_its_pieces",
            ),
            models.CheckConstraint(
                condition=Q(rent__gt=0), name="bookings_borroweditem_rent_above_zero"
            ),
            models.CheckConstraint(
                condition=Q(cost__gte=0), name="bookings_borroweditem_cost_not_negative"
            ),
        ]

    def __str__(self):
        return f"{self.pieces} {self.name}"

    @property
    def amount(self):
        return self.pieces * self.rent

    @property
    def waiting(self):
        """How many of its pieces have not left the godown."""
        return self.pieces - self.pieces_out


class FollowUp(BranchModel):
    """When to call the customer back about an estimate, and what was said on that call
    (FOLLOW-1, FOLLOW-2). An estimate has at most one open."""

    booking = models.ForeignKey(
        Booking, on_delete=models.PROTECT, related_name="+", verbose_name=_("booking")
    )
    call_on = models.DateField(_("call on"))
    # Empty until the call, or until the estimate is booked or cancelled (FOLLOW-4).
    said = models.CharField(_("what they said"), max_length=500, blank=True)
    done_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("done by"),
    )
    done_at = models.DateTimeField(_("done at"), null=True, blank=True)

    class Meta(BranchModel.Meta):
        verbose_name = _("follow-up")
        verbose_name_plural = _("follow-ups")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("booking", name="bookings_followup_booking_same_business"),
            SameBranch("booking", name="bookings_followup_booking_same_branch"),
            models.UniqueConstraint(
                fields=["booking"],
                condition=Q(done_at__isnull=True),
                name="bookings_followup_one_open",
            ),
            models.CheckConstraint(
                condition=Q(done_at__isnull=False, done_by__isnull=False)
                | Q(done_at__isnull=True, done_by__isnull=True, said=""),
                name="bookings_followup_done_whole",
            ),
        ]

    def __str__(self):
        return str(self.call_on)


# ---------------------------------------------------------------------------
# What happened to a booking


class WhyCancelled(models.TextChoices):
    """Why an estimate or a booking was cancelled, picked from a list (BOOK-20)."""

    CALLED_OFF = "called_off", _("The event was called off")
    CHOSE_ANOTHER = "chose_another", _("They chose another company")
    PRICE = "price", _("The price was too high")
    NOT_FREE = "not_free", _("The pieces were not free")
    MISTAKE = "mistake", _("Typed by mistake")


PICK_WHY = _("Pick why it is cancelled.")


class StatusChange(WrittenOnce, BranchModel):
    """One change of a booking's status: what, who and when (BOOK-2). A cancel keeps why."""

    booking = models.ForeignKey(
        Booking, on_delete=models.PROTECT, related_name="+", verbose_name=_("booking")
    )
    status = models.CharField(_("status"), max_length=20, choices=Status)
    why = models.CharField(_("why"), max_length=20, choices=WhyCancelled, blank=True)
    note = models.CharField(_("note"), max_length=200, blank=True)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))

    said_beside = ((PICK_WHY, "why"),)

    class Meta(BranchModel.Meta):
        verbose_name = _("status change")
        verbose_name_plural = _("status changes")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("booking", name="bookings_statuschange_booking_same_business"),
            SameBranch("booking", name="bookings_statuschange_booking_same_branch"),
            models.CheckConstraint(
                condition=Q(status=Status.CANCELLED, why__in=WhyCancelled.values)
                | Q(~Q(status=Status.CANCELLED), status__in=Status.values, why=""),
                name="bookings_statuschange_only_a_cancel_says_why",
                violation_error_message=PICK_WHY,
            ),
        ]

    def __str__(self):
        return self.get_status_display()


class What(models.TextChoices):
    """What changed on a saved booking (BOOK-17). Each value is the name of its column: on the
    booking, or on the line or the borrowed item that the change names."""

    CUSTOMER = "customer", _("Customer")
    EVENT = "event", _("Event")
    FIRST_DAY = "first_day", _("Event date")
    LAST_DAY = "last_day", _("Last day of the event")
    VENUE = "venue", _("Venue")
    LOADING = "loading_at", _("Loading")
    SETUP = "setup_at", _("Setup")
    BACK = "back_at", _("Back, expected")
    SITE_MANAGER = "site_manager", _("Site manager")
    SERVICE_STAFF = "service_staff", _("Service staff needed")
    CONTACT_NAME = "contact_name", _("Contact at the venue")
    CONTACT_PHONE = "contact_phone", _("Phone of the contact")
    NOTE = "note", _("Note")
    FOR_GODOWN = "for_godown", _("For the godown")
    # Of a line, or of a borrowed item.
    PIECES = "pieces", _("Pieces")
    RENT = "rent", _("Rent")
    # Of a borrowed item only.
    NAME = "name", _("Name")
    LENDER = "lender", _("Whose it is")
    COST = "cost", _("Cost to us")


#: The changes of a booking's money. A role that sees no money never gets them (ROLE-18).
ABOUT_MONEY = (What.RENT, What.COST)


class BookingChange(WrittenOnce, BranchModel):
    """One thing that changed on a saved booking: what it was, what it is, who and when
    (BOOK-17)."""

    booking = models.ForeignKey(
        Booking, on_delete=models.PROTECT, related_name="+", verbose_name=_("booking")
    )
    what = models.CharField(_("what"), max_length=20, choices=What)
    # The line it is about, by its item, or the borrowed item. Neither for the event's details.
    item = models.ForeignKey(
        Item,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("item"),
    )
    borrowed = models.ForeignKey(
        BorrowedItem,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("borrowed item"),
    )
    # As text, because it can be a day, a time, a number or a name: was() and is_now() read it.
    old_value = models.TextField(_("what it was"), blank=True)
    new_value = models.TextField(_("what it is"), blank=True)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))

    class Meta(BranchModel.Meta):
        verbose_name = _("booking change")
        verbose_name_plural = _("booking changes")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("booking", name="bookings_bookingchange_booking_same_business"),
            SameBranch("booking", name="bookings_bookingchange_booking_same_branch"),
            SameBusiness("item", name="bookings_bookingchange_item_same_business"),
            SameBusiness("borrowed", name="bookings_bookingchange_borrowed_same_business"),
            SameBranch("borrowed", name="bookings_bookingchange_borrowed_same_branch"),
            models.CheckConstraint(
                condition=Q(what__in=What.values)
                & (Q(item__isnull=True) | Q(borrowed__isnull=True)),
                name="bookings_bookingchange_about_one_thing",
            ),
        ]

    def __str__(self):
        return f"{self.get_what_display()}: {self.old_value}, {self.new_value}"

    def was(self):
        return self._read(self.old_value)

    def is_now(self):
        return self._read(self.new_value)

    @staticmethod
    def kept(value):
        """A value as this row keeps it. A customer or a venue is kept in words, because its name
        can change later."""
        if value is None:
            return ""
        if isinstance(value, Customer):
            return value.name_and_place
        if isinstance(value, datetime):
            return timezone.localtime(value).isoformat()
        return str(value)

    def _read(self, kept):
        """The value again as a day, a time or a number, so a page shows it like any other."""
        about = BorrowedItem if self.borrowed_id else BookingLine if self.item_id else Booking
        column = about._meta.get_field(self.what)
        if column.is_relation or not kept:
            return kept
        return column.to_python(kept)
