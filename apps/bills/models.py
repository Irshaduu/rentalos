"""The money of a booking: its payments (docs/rules/bills.md).

A row about money is never changed and never deleted (ADR-0024). What was paid is worked out from
the rows each time.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.template.defaultfilters import floatformat
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import Booking
from apps.businesses.constraints import SameBranch, SameBusiness
from apps.businesses.models import BranchModel, BranchQuerySet
from apps.core.money import MoneyField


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
    """Why a payment was corrected, picked from a list (BILL-19)."""

    AMOUNT = "amount", _("The amount was wrong")
    WAY = "way", _("It was paid another way")
    DATE = "date", _("The date was wrong")
    REFERENCE = "reference", _("The reference was wrong")
    CHEQUE_BACK = "cheque_back", _("The cheque came back")
    OTHER_BOOKING = "other_booking", _("It was for another booking")
    TYPED_TWICE = "typed_twice", _("It was typed twice")


#: After these the money is not on this booking, so no right payment stands beside the wrong one.
TAKEN_OFF = (WhyCorrected.CHEQUE_BACK, WhyCorrected.OTHER_BOOKING, WhyCorrected.TYPED_TWICE)

PICK_WHY = _("Pick what was wrong.")

#: The only columns of a saved payment that are ever written, all in one save, and once.
CORRECTION = (
    "corrected_at",
    "corrected_by",
    "corrected_why",
    "corrected_note",
    "corrected_key",
)


def _refuse_a_change(columns, marked):
    """Changing a payment is a programmer's mistake, so it is a TypeError, as for WrittenOnce. So is
    writing a correction again: without its mark, the wrong payment would count beside the right
    one. `marked` is a query of those among them that are corrected already."""
    if not set(columns) <= set(CORRECTION):
        raise TypeError("A payment is never changed: correct it (correct_payment()).")
    if marked.exists():
        raise TypeError("A payment is corrected once, and its mark stays.")


class PaymentQuerySet(BranchQuerySet):
    """Every query on payments says which rows it reads: counted(), corrected(), or both with a
    line that says why, `# with corrected: ...` (ADR-0024). tests/test_queries.py reads them all."""

    def counted(self):
        """The payments that count: those nobody corrected."""
        return self.filter(corrected_at=None)

    def corrected(self):
        """The wrong ones, which are kept and count in nothing (BILL-19)."""
        return self.filter(corrected_at__isnull=False)

    def update(self, **kwargs):
        _refuse_a_change(kwargs, self.corrected())
        return super().update(**kwargs)

    def bulk_create(self, objs, *args, update_conflicts=False, **kwargs):
        if update_conflicts:
            raise TypeError("A payment is never changed: a row that is there already stays.")
        return super().bulk_create(objs, *args, **kwargs)


class Payment(BranchModel):
    """Money that moved for a booking, one way of one payment (BILL-14, BILL-15). Never changed: a
    wrong one is marked as corrected, and the right one is a new row (BILL-19)."""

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

    class Meta(BranchModel.Meta):
        verbose_name = _("payment")
        verbose_name_plural = _("payments")
        constraints = [
            *BranchModel.Meta.constraints,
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
        return f"{self.get_way_display() or self.get_kind_display()} ₹{self.shown_amount}"

    def save(self, **kwargs):
        if not self._state.adding or kwargs.get("force_update"):
            # not for_business: this one row, by its own key.
            marked = Payment.objects.filter(pk=self.pk).corrected()
            _refuse_a_change(kwargs.get("update_fields") or ["every column"], marked)
        super().save(**kwargs)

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
