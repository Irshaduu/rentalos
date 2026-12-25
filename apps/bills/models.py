"""The money of a booking: its extra charges, its final bill and its payments (docs/rules/bills.md).

A row about money is never changed and never deleted (ADR-0024): a wrong payment is marked as
corrected, and a wrong final bill as cancelled. What was paid, a total and a balance are worked out
from the rows each time.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.template.defaultfilters import floatformat
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import Booking, Status
from apps.businesses.constraints import SameBranch, SameBusiness
from apps.businesses.models import BranchModel, BranchQuerySet, WrittenOnce
from apps.core.money import MoneyField, in_rupees

# ---------------------------------------------------------------------------
# Rows about money that are never changed


class MarkedOnceQuerySet(BranchQuerySet):
    """Every query on payments and on final bills says which rows it reads: counted(), the wrong
    ones, or both with a line that says why, `# with corrected: ...` or `# with cancelled: ...`
    (ADR-0024). tests/test_queries.py reads them all."""

    def counted(self):
        """The rows that count: those nobody marked."""
        return self.filter(**{self.model.MARK[0]: None})

    def marked(self):
        return self.filter(**{f"{self.model.MARK[0]}__isnull": False})

    def update(self, **kwargs):
        self.model.refuse_a_change(kwargs, self.marked())
        return super().update(**kwargs)

    def bulk_create(self, objs, *args, update_conflicts=False, **kwargs):
        if update_conflicts:
            raise TypeError(f"{self.model.NEVER_CHANGED} A row that is there already stays.")
        return super().bulk_create(objs, *args, **kwargs)


class MarkedOnce(BranchModel):
    """A row about money. Nothing of it changes, but for the mark that says it was wrong: who, when
    and why, written once and in one save. A marked row is kept, and counts in nothing."""

    #: The only columns of a saved row that are ever written. The first says when.
    MARK: tuple[str, ...] = ()
    NEVER_CHANGED = ""
    MARKED_ONCE = ""

    class Meta(BranchModel.Meta):
        abstract = True

    def save(self, **kwargs):
        if not self._state.adding or kwargs.get("force_update"):
            # not for_business: this one row, by its own key.
            marked = type(self).objects.filter(pk=self.pk).marked()
            self.refuse_a_change(kwargs.get("update_fields") or ["every column"], marked)
        super().save(**kwargs)

    @classmethod
    def refuse_a_change(cls, columns, marked):
        """Changing such a row is a programmer's mistake, so it is a TypeError, as for WrittenOnce.
        So is writing its mark again: without it, the wrong row would count beside the right one.
        `marked` is a query of those among them that are marked already."""
        if not set(columns) <= set(cls.MARK):
            raise TypeError(cls.NEVER_CHANGED)
        if marked.exists():
            raise TypeError(cls.MARKED_ONCE)


# ---------------------------------------------------------------------------
# Payments


class Kind(models.TextChoices):
    """What a row of money is. The words stand before its day, like Paid 5 Dec."""

    RECEIVED = "received", _("Paid")
    GIVEN_BACK = "given_back", _("Given back")
    KEPT = "kept", _("Cancellation charge")
    MOVED_OUT = "moved_out", _("Moved to another booking")
    MOVED_IN = "moved_in", _("Moved from another booking")


#: The kinds that take from what was paid on a booking. The others add to it.
TAKES = (Kind.GIVEN_BACK, Kind.KEPT, Kind.MOVED_OUT)
#: The kinds where money changed hands, so each has its way.
HAS_A_WAY = (Kind.RECEIVED, Kind.GIVEN_BACK)


class Way(models.TextChoices):
    """How money was paid (BILL-14)."""

    CASH = "cash", _("Cash")
    UPI = "upi", _("UPI")
    BANK_TRANSFER = "bank_transfer", _("Bank transfer")
    CHEQUE = "cheque", _("Cheque")


class WhyCorrected(models.TextChoices):
    """Why a row of money was corrected, picked from a list (BILL-19, BILL-26)."""

    AMOUNT = "amount", _("The amount was wrong")
    WAY = "way", _("It was paid another way")
    DATE = "date", _("The date was wrong")
    REFERENCE = "reference", _("The reference was wrong")
    CHEQUE_BACK = "cheque_back", _("The cheque came back")
    OTHER_BOOKING = "other_booking", _("It was for another booking")
    TYPED_TWICE = "typed_twice", _("It was typed twice")
    DECIDED = "decided", _("It was decided otherwise")


#: After these the money is not on this booking, so no right payment stands beside the wrong one.
TAKEN_OFF = (WhyCorrected.CHEQUE_BACK, WhyCorrected.OTHER_BOOKING, WhyCorrected.TYPED_TWICE)

#: What can be wrong with each kind of money. Money that was given back, kept or moved has no right
#: row beside the wrong one: it waits again, and is given back, kept or moved once more (BILL-26).
WHY_WRONG = {
    Kind.RECEIVED: tuple(why for why in WhyCorrected if why != WhyCorrected.DECIDED),
    Kind.GIVEN_BACK: tuple(WhyCorrected),
} | dict.fromkeys(
    (Kind.KEPT, Kind.MOVED_OUT, Kind.MOVED_IN),
    (WhyCorrected.DECIDED, WhyCorrected.AMOUNT, WhyCorrected.OTHER_BOOKING),
)

PICK_WHY = _("Pick what was wrong.")

#: The only columns of a saved payment that are ever written, all in one save, and once.
CORRECTION = (
    "corrected_at",
    "corrected_by",
    "corrected_why",
    "corrected_note",
    "corrected_key",
)


class PaymentQuerySet(MarkedOnceQuerySet):
    def corrected(self):
        """The wrong ones, which are kept and count in nothing (BILL-19)."""
        return self.marked()


class Payment(MarkedOnce):
    """Money that moved for a booking, one way of one payment (BILL-14, BILL-15). Never changed: a
    wrong one is marked as corrected, and the right one is a new row (BILL-19)."""

    MARK = CORRECTION
    NEVER_CHANGED = "A payment is never changed: correct it (correct_payment() or correct_taken())."
    MARKED_ONCE = "A payment is corrected once, and its mark stays."

    #: The other booking of money that was moved. A selector that shows payments fills it in.
    moved_with = None

    booking = models.ForeignKey(
        Booking, on_delete=models.PROTECT, related_name="+", verbose_name=_("booking")
    )
    kind = models.CharField(_("kind"), max_length=20, choices=Kind)
    way = models.CharField(_("how"), max_length=20, choices=Way, blank=True)
    # Always above 0. The kind says which way the money went.
    amount = MoneyField(_("amount"))
    # The day the money moved, as a person typed it.
    paid_on = models.DateField(_("date"))
    reference = models.CharField(_("reference"), max_length=100, blank=True)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))
    # The key of the form that saved it. A payment in two ways is two rows with one key, and the
    # right payment beside a wrong one has the key that the wrong one was corrected with.
    send_key = models.UUIDField(_("key of its form"))

    corrected_at = models.DateTimeField(_("corrected at"), null=True, blank=True)
    corrected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("corrected by"),
    )
    corrected_why = models.CharField(
        _("why it was corrected"), max_length=20, choices=WhyCorrected, blank=True
    )
    corrected_note = models.CharField(_("note"), max_length=200, blank=True)
    corrected_key = models.UUIDField(_("key of the form that corrected it"), null=True, blank=True)

    objects = PaymentQuerySet.as_manager()

    class Meta(MarkedOnce.Meta):
        verbose_name = _("payment")
        verbose_name_plural = _("payments")
        constraints = [
            *MarkedOnce.Meta.constraints,
            SameBusiness("booking", name="bills_payment_booking_same_business"),
            SameBranch("booking", name="bills_payment_booking_same_branch"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="bills_payment_above_zero"),
            models.CheckConstraint(
                condition=Q(kind__in=HAS_A_WAY, way__in=Way.values)
                | Q(~Q(kind__in=HAS_A_WAY), kind__in=Kind.values, way=""),
                name="bills_payment_way_of_its_kind",
            ),
            # One form saves each way once, however many times it is sent (BILL-20).
            models.UniqueConstraint(
                fields=["send_key", "kind", "way"], name="bills_payment_send_once"
            ),
            models.CheckConstraint(
                condition=Q(
                    corrected_at__isnull=True,
                    corrected_by__isnull=True,
                    corrected_why="",
                    corrected_note="",
                    corrected_key__isnull=True,
                )
                | Q(
                    corrected_at__isnull=False,
                    corrected_by__isnull=False,
                    corrected_why__in=WhyCorrected.values,
                    corrected_key__isnull=False,
                ),
                name="bills_payment_corrected_whole",
            ),
        ]

    def __str__(self):
        return f"{self.get_way_display() or self.get_kind_display()} {in_rupees(self.amount)}"

    def clean(self):
        super().clean()
        if self.corrected_why and self.corrected_why not in WHY_WRONG[self.kind]:
            raise ValidationError({"corrected_why": PICK_WHY})

    @property
    def kind_in_words(self):
        """What it is, before its day: like Paid, or Moved to booking 118."""
        if self.moved_with is None:
            return self.get_kind_display()
        number = {"number": self.moved_with.number}
        if self.takes:
            return _("Moved to booking %(number)s") % number
        return _("Moved from booking %(number)s") % number

    @property
    def kind_before_its_day(self):
        """The same with its day after it. A comma keeps the number of a booking apart from it:
        "booking 118 25 Dec" reads as one number."""
        return f"{self.kind_in_words}," if self.moved_with else self.kind_in_words

    @property
    def shown_amount(self):
        return floatformat(self.amount, "-2g")

    @property
    def takes(self):
        """Whether it takes from what was paid on its booking."""
        return self.kind in TAKES

    @property
    def paid(self):
        """What it does to what was paid on its booking."""
        return -self.amount if self.takes else self.amount


# ---------------------------------------------------------------------------
# The extra charges


class Charge(models.TextChoices):
    """What can be charged beside the rent, in the order of the form and of the bill (BILL-4)."""

    TRANSPORT = "transport", _("Transport")
    LOADING = "loading", _("Loading and unloading")
    WASHING = "washing", _("Washing")
    SETUP = "setup", _("Setup")
    SERVICE_STAFF = "service_staff", _("Service staff")


#: Where a booking is when its extra charges can be typed: from the yes of the customer until the
#: final bill.
TAKES_CHARGES = (Status.BOOKED, Status.OUT, Status.BACK)


class ExtraCharge(BranchModel):
    """One typed total of a booking, saved before its final bill is made (BILL-4). It can change
    until then, and the bill keeps its own copy, so it needs no history (ADR-0024). One that was
    emptied again stays with 0, and is on no bill."""

    # The rule of one row for each charge has an index, which also finds the charges of a booking.
    booking = models.ForeignKey(
        Booking,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
        verbose_name=_("booking"),
    )
    charge = models.CharField(_("what for"), max_length=20, choices=Charge)
    amount = MoneyField(_("amount"), allow_zero=True)

    class Meta(BranchModel.Meta):
        verbose_name = _("extra charge")
        verbose_name_plural = _("extra charges")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("booking", name="bills_extracharge_booking_same_business"),
            SameBranch("booking", name="bills_extracharge_booking_same_branch"),
            models.UniqueConstraint(
                fields=["booking", "charge"], name="bills_extracharge_once_each"
            ),
            models.CheckConstraint(
                condition=Q(charge__in=Charge.values), name="bills_extracharge_known"
            ),
            models.CheckConstraint(
                condition=Q(amount__gte=0), name="bills_extracharge_not_negative"
            ),
        ]

    def __str__(self):
        return f"{self.get_charge_display()} {self.amount}"


# ---------------------------------------------------------------------------
# The final bill

#: A financial year goes from April to March.
APRIL = 4


def financial_year_of(day):
    """The financial year of a day, by the year it begins in: 2026 for 26-27."""
    return day.year if day.month >= APRIL else day.year - 1


class BillCounter(BranchModel):
    """The last number given to a final bill in a branch, in one financial year (BILL-12). A row,
    and never a sequence of PostgreSQL: that one skips a number when a save fails."""

    financial_year = models.PositiveSmallIntegerField(_("financial year"))
    last_number = models.PositiveIntegerField(_("last number"), default=0)

    class Meta(BranchModel.Meta):
        verbose_name = _("bill counter")
        verbose_name_plural = _("bill counters")
        constraints = [
            *BranchModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["branch", "financial_year"], name="bills_billcounter_one_each_year"
            ),
        ]

    def __str__(self):
        return self.number

    @property
    def number(self):
        """The last number as it prints, like 26-27/0001."""
        year = self.financial_year
        return f"{year % 100:02d}-{(year + 1) % 100:02d}/{self.last_number:04d}"


class RoundTo(models.TextChoices):
    """Which way the final bill is rounded, picked and never typed (BILL-6)."""

    DOWN = "down", _("Down")
    NONE = "none", _("None")
    UP = "up", _("Up")


#: The final bill is rounded to this many rupees, so a round-off is always less.
ROUND_TO = 10


class WhyBillCancelled(models.TextChoices):
    """Why a final bill was cancelled, picked from a list (BILL-13)."""

    AMOUNT = "amount", _("A wrong charge or discount")
    CAME_BACK = "came_back", _("Missing pieces came back")
    COUNT = "count", _("The count was wrong")
    TOO_EARLY = "too_early", _("It was made too early")


PICK_WHY_CANCELLED = _("Pick why it is cancelled.")

#: The only columns of a saved final bill that are ever written, all in one save, and once.
CANCEL = ("cancelled_at", "cancelled_by", "cancelled_why", "cancelled_note")


class FinalBillQuerySet(MarkedOnceQuerySet):
    def cancelled(self):
        """Those that count no more. Each is kept with its number (BILL-13)."""
        return self.marked()


class FinalBill(MarkedOnce):
    """The final bill of a booking (BILL-7), with its own copy of whatever it prints, so nothing
    that changes later changes a bill (BILL-11). Its total is no column: it is worked out from its
    lines (Sums in selectors.py). A wrong one is cancelled, and a new one takes the next number
    (BILL-13)."""

    MARK = CANCEL
    NEVER_CHANGED = "A final bill is never changed: cancel it (cancel_final_bill())."
    MARKED_ONCE = "A final bill is cancelled once, and its mark stays."

    booking = models.ForeignKey(
        Booking, on_delete=models.PROTECT, related_name="+", verbose_name=_("booking")
    )
    # Like 26-27/0001 (BILL-12).
    number = models.CharField(_("number"), max_length=16)
    # The words of the booking that day. Its customer can be renamed, or put together with another.
    customer = models.CharField(_("customer"), max_length=100)
    event = models.CharField(_("event"), max_length=100)
    first_day = models.DateField(_("event date"))
    last_day = models.DateField(_("last day of the event"))
    venue = models.CharField(_("venue"), max_length=202)
    discount = MoneyField(_("discount"), allow_zero=True)
    round_off = MoneyField(_("round-off"), allow_negative=True)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))

    cancelled_at = models.DateTimeField(_("cancelled at"), null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("cancelled by"),
    )
    cancelled_why = models.CharField(
        _("why it was cancelled"), max_length=20, choices=WhyBillCancelled, blank=True
    )
    cancelled_note = models.CharField(_("note"), max_length=200, blank=True)

    objects = FinalBillQuerySet.as_manager()

    class Meta(MarkedOnce.Meta):
        verbose_name = _("final bill")
        verbose_name_plural = _("final bills")
        constraints = [
            *MarkedOnce.Meta.constraints,
            SameBusiness("booking", name="bills_finalbill_booking_same_business"),
            SameBranch("booking", name="bills_finalbill_booking_same_branch"),
            # So its lines can be held to its own branch (SameBranch).
            models.UniqueConstraint(fields=["branch", "id"], name="bills_finalbill_branch_id"),
            models.UniqueConstraint(
                fields=["branch", "number"], name="bills_finalbill_number_once"
            ),
            # BILL-7
            models.UniqueConstraint(
                fields=["booking"],
                condition=Q(cancelled_at__isnull=True),
                name="bills_finalbill_one_that_counts",
            ),
            models.CheckConstraint(
                condition=Q(number__regex=r"^[0-9]{2}-[0-9]{2}/[0-9]{4,}$"),
                name="bills_finalbill_number_shape",
            ),
            models.CheckConstraint(
                condition=Q(discount__gte=0), name="bills_finalbill_discount_not_negative"
            ),
            models.CheckConstraint(
                condition=Q(round_off__gt=-ROUND_TO, round_off__lt=ROUND_TO),
                name="bills_finalbill_round_off_is_small",
            ),
            models.CheckConstraint(
                condition=Q(
                    cancelled_at__isnull=True,
                    cancelled_by__isnull=True,
                    cancelled_why="",
                    cancelled_note="",
                )
                | Q(
                    cancelled_at__isnull=False,
                    cancelled_by__isnull=False,
                    cancelled_why__in=WhyBillCancelled.values,
                ),
                name="bills_finalbill_cancelled_whole",
            ),
        ]

    def __str__(self):
        return self.number

    @property
    def day(self):
        """Its date is the day it was made (BILL-12)."""
        return timezone.localdate(self.made_at)


class LineKind(models.TextChoices):
    """What a line of a final bill is for, in the order of the bill (BILL-3)."""

    RENT = "rent", _("Rent")
    BORROWED = "borrowed", _("Other items")
    CHARGE = "charge", _("Extra charges")
    MISSING = "missing", _("Missing")
    BROKEN = "broken", _("Broken")


class FinalBillLine(WrittenOnce, BranchModel):
    """One line of a final bill, as it was printed (BILL-11). Before the bill is made, the page
    shows the same lines, and they are not saved yet (draft_of() in selectors.py)."""

    # The rule of one line for each place has an index, which also finds the lines of a bill.
    bill = models.ForeignKey(
        FinalBill,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
        verbose_name=_("final bill"),
    )
    # From 1, down the bill.
    place = models.PositiveSmallIntegerField(_("place"))
    kind = models.CharField(_("kind"), max_length=20, choices=LineKind)
    # The category of a rented item. The others stand under their kind.
    category = models.CharField(_("category"), max_length=100, blank=True)
    name = models.CharField(_("name"), max_length=100)
    # An extra charge has only its amount.
    pieces = models.PositiveIntegerField(_("pieces"), null=True, blank=True)
    # Of one piece: its rent, or what it costs when it is missing or broken.
    price = MoneyField(_("price of one"), null=True, blank=True)
    amount = MoneyField(_("amount"))

    class Meta(BranchModel.Meta):
        verbose_name = _("line of a final bill")
        verbose_name_plural = _("lines of a final bill")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("bill", name="bills_finalbillline_bill_same_business"),
            SameBranch("bill", name="bills_finalbillline_bill_same_branch"),
            models.UniqueConstraint(
                fields=["bill", "place"], name="bills_finalbillline_place_once"
            ),
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="bills_finalbillline_amount_above_zero"
            ),
            models.CheckConstraint(
                condition=Q(price__gt=0), name="bills_finalbillline_price_above_zero"
            ),
            models.CheckConstraint(
                condition=Q(kind=LineKind.CHARGE, pieces__isnull=True, price__isnull=True)
                | Q(
                    kind__in=[kind for kind in LineKind.values if kind != LineKind.CHARGE],
                    pieces__isnull=False,
                    price__isnull=False,
                    amount=F("pieces") * F("price"),
                ),
                name="bills_finalbillline_adds_up",
            ),
        ]

    def __str__(self):
        return f"{self.name}, {self.amount}"
