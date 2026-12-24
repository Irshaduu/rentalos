"""The loads that left the godown, and the prints of their Loading Sheets.

The rules: docs/rules/godown.md. How many pieces of a line are out stands on the line itself, in
`bookings`, because its pages and its holds need it (docs/ARCHITECTURE.md). Each save writes both,
and a test holds that a line has the sum of the Outs that count.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import Booking, BookingLine, BorrowedItem
from apps.businesses.constraints import SameBranch, SameBusiness
from apps.businesses.models import BranchModel, WrittenOnce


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


class Out(BranchModel):
    """One load of a booking that left the godown: who marked it and when. A second trip is a second
    one (GODOWN-11). One that was undone is kept and marked, and counts no more (GODOWN-9)."""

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
        verbose_name = _("Out")
        verbose_name_plural = _("Outs")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("booking", name="godown_out_booking_same_business"),
            SameBranch("booking", name="godown_out_booking_same_branch"),
            # So its lines can be held to its own branch (SameBranch).
            models.UniqueConstraint(fields=["branch", "id"], name="godown_out_branch_id"),
            models.CheckConstraint(
                condition=Q(undone_at__isnull=True, undone_by__isnull=True)
                | Q(undone_at__isnull=False, undone_by__isnull=False),
                name="godown_out_undone_whole",
            ),
        ]

    def __str__(self):
        return f"{self.booking.number}, {self.made_at}"


class OutLine(WrittenOnce, BranchModel):
    """The pieces of one line, or of one borrowed item, in a load: how many were booked, and how
    many really left (GODOWN-7)."""

    # The two rules of one row for each have an index, which also finds the lines of an Out.
    out = models.ForeignKey(
        Out, on_delete=models.PROTECT, related_name="+", db_index=False, verbose_name=_("Out")
    )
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
    booked = models.PositiveIntegerField(_("booked"))
    loaded = models.PositiveIntegerField(_("loaded"))

    class Meta(BranchModel.Meta):
        verbose_name = _("line of an Out")
        verbose_name_plural = _("lines of an Out")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("out", name="godown_outline_out_same_business"),
            SameBranch("out", name="godown_outline_out_same_branch"),
            SameBusiness("line", name="godown_outline_line_same_business"),
            SameBranch("line", name="godown_outline_line_same_branch"),
            SameBusiness("borrowed", name="godown_outline_borrowed_same_business"),
            SameBranch("borrowed", name="godown_outline_borrowed_same_branch"),
            models.UniqueConstraint(fields=["out", "line"], name="godown_outline_line_once"),
            models.UniqueConstraint(
                fields=["out", "borrowed"], name="godown_outline_borrowed_once"
            ),
            models.CheckConstraint(
                condition=Q(line__isnull=False, borrowed__isnull=True)
                | Q(line__isnull=True, borrowed__isnull=False),
                name="godown_outline_about_one_thing",
            ),
        ]

    def __str__(self):
        return f"{self.loaded} {self.line or self.borrowed}"

    @property
    def part(self):
        """Its line, or its borrowed item."""
        return self.line or self.borrowed
