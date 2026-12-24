"""What happens to a load of the godown: its Loading Sheet is printed, it leaves, it comes back
and is counted, and what is gone from it comes back later or stays gone.

The rules: docs/rules/godown.md. How many pieces of a line are out stands on the line itself, in
`bookings`, because its pages and its holds need it (docs/ARCHITECTURE.md). Each save writes both,
and a test holds that a line has the sum of the Outs that count.

What is missing or broken now is no column: it is worked out from the rows (gone_now() in
selectors.py, ADR-0021).
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import Booking, BookingLine, BorrowedItem
from apps.businesses.constraints import SameBranch, SameBusiness
from apps.businesses.models import BranchModel, WrittenOnce
from apps.core.money import MoneyField


class SheetPrint(WrittenOnce, BranchModel):
    """One print of a Loading Sheet: who, when, and a mark of what it held, so a paper that is not
    right any more is caught (GODOWN-5)."""

    booking = models.ForeignKey(
        Booking, on_delete=models.PROTECT, related_name="+", verbose_name=_("booking")
    )
    # 1 for the first load, 2 for a second trip, which has a sheet of its own (GODOWN-11).
    trip = models.PositiveSmallIntegerField(_("trip"))
    # Of this trip. A print of a sheet that did not change has the number of the one before it.
    copy = models.PositiveSmallIntegerField(_("copy"))
    mark = models.CharField(_("mark of what it held"), max_length=64)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))

    class Meta(BranchModel.Meta):
        verbose_name = _("sheet print")
        verbose_name_plural = _("sheet prints")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("booking", name="godown_sheetprint_booking_same_business"),
            SameBranch("booking", name="godown_sheetprint_booking_same_branch"),
            models.CheckConstraint(
                condition=Q(trip__gte=1, copy__gte=1), name="godown_sheetprint_counted_from_1"
            ),
        ]

    def __str__(self):
        return f"{self.booking.number}, {self.made_at}"


class Undoable(BranchModel):
    """Something a person marked in the godown, with who and when. A wrong one is kept and marked as
    undone, and counts no more."""

    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))
    undone_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("undone by"),
    )
    undone_at = models.DateTimeField(_("undone at"), null=True, blank=True)

    class Meta(BranchModel.Meta):
        abstract = True
        constraints = [
            *BranchModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(undone_at__isnull=True, undone_by__isnull=True)
                | Q(undone_at__isnull=False, undone_by__isnull=False),
                name="%(app_label)s_%(class)s_undone_whole",
            ),
        ]


class AboutOnePart(BranchModel):
    """A row about one part of a load: a line of the booking, or a borrowed item."""

    line = models.ForeignKey(
        BookingLine,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("booking line"),
    )
    borrowed = models.ForeignKey(
        BorrowedItem,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("borrowed item"),
    )

    class Meta(BranchModel.Meta):
        abstract = True
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("line", name="%(app_label)s_%(class)s_line_same_business"),
            SameBranch("line", name="%(app_label)s_%(class)s_line_same_branch"),
            SameBusiness("borrowed", name="%(app_label)s_%(class)s_borrowed_same_business"),
            SameBranch("borrowed", name="%(app_label)s_%(class)s_borrowed_same_branch"),
            models.CheckConstraint(
                condition=Q(line__isnull=False, borrowed__isnull=True)
                | Q(line__isnull=True, borrowed__isnull=False),
                name="%(app_label)s_%(class)s_about_one_thing",
            ),
        ]

    @property
    def part(self):
        """Its line, or its borrowed item."""
        return self.line or self.borrowed

    @property
    def name(self):
        """The item's name, or the borrowed item's own."""
        return self.line.item.name if self.line else self.borrowed.name


# ---------------------------------------------------------------------------
# It leaves


class Out(Undoable):
    """One load of a booking that left the godown: who marked it and when. A second trip is a second
    one (GODOWN-11). One that was undone is kept and marked, and counts no more (GODOWN-9)."""

    booking = models.ForeignKey(
        Booking, on_delete=models.PROTECT, related_name="+", verbose_name=_("booking")
    )

    class Meta(Undoable.Meta):
        verbose_name = _("Out")
        verbose_name_plural = _("Outs")
        constraints = [
            *Undoable.Meta.constraints,
            SameBusiness("booking", name="godown_out_booking_same_business"),
            SameBranch("booking", name="godown_out_booking_same_branch"),
            # So its lines can be held to its own branch (SameBranch).
            models.UniqueConstraint(fields=["branch", "id"], name="godown_out_branch_id"),
        ]

    def __str__(self):
        return f"{self.booking.number}, {self.made_at}"


class OutLine(WrittenOnce, AboutOnePart):
    """The pieces of one line, or of one borrowed item, in a load: how many were booked, and how
    many really left (GODOWN-7)."""

    # The two rules of one row for each have an index, which also finds the lines of an Out.
    out = models.ForeignKey(
        Out, on_delete=models.PROTECT, related_name="+", db_index=False, verbose_name=_("Out")
    )
    booked = models.PositiveIntegerField(_("booked"))
    loaded = models.PositiveIntegerField(_("loaded"))

    class Meta(AboutOnePart.Meta):
        verbose_name = _("line of an Out")
        verbose_name_plural = _("lines of an Out")
        constraints = [
            *AboutOnePart.Meta.constraints,
            SameBusiness("out", name="godown_outline_out_same_business"),
            SameBranch("out", name="godown_outline_out_same_branch"),
            models.UniqueConstraint(fields=["out", "line"], name="godown_outline_line_once"),
            models.UniqueConstraint(
                fields=["out", "borrowed"], name="godown_outline_borrowed_once"
            ),
        ]

    def __str__(self):
        return f"{self.loaded} {self.part}"


# ---------------------------------------------------------------------------
# It comes back


class ReturnCheck(BranchModel):
    """One count of everything that came back from a booking: who counted and when. A new count
    takes the place of the one before, which is kept and marked (GODOWN-17)."""

    booking = models.ForeignKey(
        Booking, on_delete=models.PROTECT, related_name="+", verbose_name=_("booking")
    )
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))
    # When it was counted again. Who did that stands on the new count.
    replaced_at = models.DateTimeField(_("counted again at"), null=True, blank=True)

    class Meta(BranchModel.Meta):
        verbose_name = _("return check")
        verbose_name_plural = _("return checks")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("booking", name="godown_returncheck_booking_same_business"),
            SameBranch("booking", name="godown_returncheck_booking_same_branch"),
            # So its lines can be held to its own branch (SameBranch).
            models.UniqueConstraint(fields=["branch", "id"], name="godown_returncheck_branch_id"),
            models.UniqueConstraint(
                fields=["booking"],
                condition=Q(replaced_at__isnull=True),
                name="godown_returncheck_one_that_counts",
            ),
        ]

    def __str__(self):
        return f"{self.booking.number}, {self.made_at}"


class ReturnLine(WrittenOnce, AboutOnePart):
    """The count of one line, or of one borrowed item: how many went out, how many came back, and
    how many of those are broken (GODOWN-12)."""

    # The two rules of one row for each have an index, which also finds the lines of a count.
    count = models.ForeignKey(
        ReturnCheck,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
        verbose_name=_("return check"),
    )
    sent = models.PositiveIntegerField(_("sent"))
    back = models.PositiveIntegerField(_("came back"))
    broken = models.PositiveIntegerField(_("broken"))

    class Meta(AboutOnePart.Meta):
        verbose_name = _("line of a return check")
        verbose_name_plural = _("lines of a return check")
        constraints = [
            *AboutOnePart.Meta.constraints,
            SameBusiness("count", name="godown_returnline_count_same_business"),
            SameBranch("count", name="godown_returnline_count_same_branch"),
            models.UniqueConstraint(fields=["count", "line"], name="godown_returnline_line_once"),
            models.UniqueConstraint(
                fields=["count", "borrowed"], name="godown_returnline_borrowed_once"
            ),
            # GODOWN-13
            models.CheckConstraint(
                condition=Q(back__lte=F("sent"), broken__lte=F("back")),
                name="godown_returnline_never_more_than_sent",
            ),
        ]

    def __str__(self):
        return f"{self.back} of {self.sent} {self.part}"


# ---------------------------------------------------------------------------
# What is gone from it


class GoneKind(models.TextChoices):
    MISSING = "missing", _("Missing")
    BROKEN = "broken", _("Broken")


class GonePieces(WrittenOnce, AboutOnePart):
    """The pieces of one line that a return check found missing, or broken (GODOWN-15), with what
    the item cost that day (GODOWN-16). What happened to them later are its steps."""

    # The two rules of one row for each have an index, which also finds the rows of a count.
    count = models.ForeignKey(
        ReturnCheck,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
        verbose_name=_("return check"),
    )
    kind = models.CharField(_("kind"), max_length=20, choices=GoneKind)
    pieces = models.PositiveIntegerField(_("pieces"))
    # Of one piece. Empty when the item had none that day: then the one set later counts. A borrowed
    # item never has one here: a person types it (BorrowedPrice, GODOWN-23).
    price = MoneyField(_("price of one"), null=True, blank=True)

    class Meta(AboutOnePart.Meta):
        verbose_name = _("gone pieces")
        verbose_name_plural = _("gone pieces")
        constraints = [
            *AboutOnePart.Meta.constraints,
            SameBusiness("count", name="godown_gonepieces_count_same_business"),
            SameBranch("count", name="godown_gonepieces_count_same_branch"),
            # So its steps can be held to its own branch (SameBranch).
            models.UniqueConstraint(fields=["branch", "id"], name="godown_gonepieces_branch_id"),
            models.UniqueConstraint(
                fields=["count", "line", "kind"], name="godown_gonepieces_line_once"
            ),
            models.UniqueConstraint(
                fields=["count", "borrowed", "kind"], name="godown_gonepieces_borrowed_once"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=GoneKind.values), name="godown_gonepieces_kind_known"
            ),
            models.CheckConstraint(
                condition=Q(pieces__gt=0), name="godown_gonepieces_pieces_above_zero"
            ),
            models.CheckConstraint(
                condition=Q(price__gt=0), name="godown_gonepieces_price_above_zero"
            ),
            models.CheckConstraint(
                condition=Q(borrowed__isnull=True) | Q(price__isnull=True),
                name="godown_gonepieces_no_price_of_a_borrowed_one",
            ),
        ]

    def __str__(self):
        return f"{self.pieces} {self.part}, {self.get_kind_display()}"


class Step(models.TextChoices):
    """What happened to gone pieces after the count."""

    CAME_BACK_WHOLE = "came_back_whole", _("Came back whole")
    CAME_BACK_BROKEN = "came_back_broken", _("Came back broken")
    # The final bill took every open piece of the row, missing or broken (GODOWN-20).
    CHARGED = "charged", _("Charged")
    # A charged piece came back whole after its bill, and the charge stays (GODOWN-21).
    FOUND = "found", _("Found")


class GoneStep(Undoable):
    """Something that happened later to some of the gone pieces of one row: how many, who and when.
    Missing pieces that come back are whole, which makes them Recovered, or broken (GODOWN-19). The
    final bill charges what is still open, and a charged piece can be Found later (GODOWN-21).
    Marked by mistake, a step is undone, and the pieces are missing again (GODOWN-24). When the
    final bill is cancelled its charge is undone, and they are open again (BILL-13)."""

    gone = models.ForeignKey(
        GonePieces, on_delete=models.PROTECT, related_name="+", verbose_name=_("gone pieces")
    )
    step = models.CharField(_("step"), max_length=20, choices=Step)
    pieces = models.PositiveIntegerField(_("pieces"))
    # The key of the form that saved it. Whole and broken ones typed together are two rows with one
    # key, and are undone together. What one final bill charged has the key of the bill.
    send_key = models.UUIDField(_("key of its form"))

    class Meta(Undoable.Meta):
        verbose_name = _("step of gone pieces")
        verbose_name_plural = _("steps of gone pieces")
        constraints = [
            *Undoable.Meta.constraints,
            SameBusiness("gone", name="godown_gonestep_gone_same_business"),
            SameBranch("gone", name="godown_gonestep_gone_same_branch"),
            # One form saves each step once, however many times it is sent. A final bill charges
            # many rows with its one key, and each row once.
            models.UniqueConstraint(
                fields=["send_key", "step"],
                condition=~Q(step=Step.CHARGED),
                name="godown_gonestep_send_once",
            ),
            models.UniqueConstraint(
                fields=["gone"],
                condition=Q(step=Step.CHARGED, undone_at__isnull=True),
                name="godown_gonestep_charged_once",
            ),
            models.CheckConstraint(
                condition=Q(step__in=Step.values), name="godown_gonestep_step_known"
            ),
            models.CheckConstraint(
                condition=Q(pieces__gt=0), name="godown_gonestep_pieces_above_zero"
            ),
        ]

    def __str__(self):
        return f"{self.pieces} {self.get_step_display()}"


# ---------------------------------------------------------------------------
# A borrowed item


class BorrowedPrice(WrittenOnce, BranchModel):
    """What one piece of a borrowed item costs when it is missing or broken, as the Owner or the
    Accountant typed it (GODOWN-23). The newest one counts."""

    borrowed = models.ForeignKey(
        BorrowedItem, on_delete=models.PROTECT, related_name="+", verbose_name=_("borrowed item")
    )
    price = MoneyField(_("price of one"))
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))

    class Meta(BranchModel.Meta):
        verbose_name = _("price of a borrowed piece")
        verbose_name_plural = _("prices of borrowed pieces")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("borrowed", name="godown_borrowedprice_borrowed_same_business"),
            SameBranch("borrowed", name="godown_borrowedprice_borrowed_same_branch"),
            models.CheckConstraint(
                condition=Q(price__gt=0), name="godown_borrowedprice_price_above_zero"
            ),
        ]

    def __str__(self):
        return f"{self.borrowed.name}, {self.price}"


class GivenBack(Undoable):
    """Pieces of a borrowed item that went back to their owner (BORROW-4). One row each time."""

    borrowed = models.ForeignKey(
        BorrowedItem, on_delete=models.PROTECT, related_name="+", verbose_name=_("borrowed item")
    )
    pieces = models.PositiveIntegerField(_("pieces"))

    class Meta(Undoable.Meta):
        verbose_name = _("given back")
        verbose_name_plural = _("given back")
        constraints = [
            *Undoable.Meta.constraints,
            SameBusiness("borrowed", name="godown_givenback_borrowed_same_business"),
            SameBranch("borrowed", name="godown_givenback_borrowed_same_branch"),
            models.CheckConstraint(
                condition=Q(pieces__gt=0), name="godown_givenback_pieces_above_zero"
            ),
        ]

    def __str__(self):
        return f"{self.pieces} {self.borrowed.name}"
