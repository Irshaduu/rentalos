"""Shared by the tests of the godown."""

import pytest
from django.db.models import Sum

from apps.bookings.models import HOLDING, Booking, BookingLine, BorrowedItem, Status
from apps.bookings.selectors import waiting_load
from apps.bookings.tests.conftest import NOW, Office
from apps.godown.models import Out, OutLine
from apps.godown.selectors import last_out
from apps.godown.services import mark_out, undo_out
from apps.stock.holds import HoldKind, holds_of
from apps.stock.models import Item
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory


class Yard(Office):
    """The office, with the loads that leave its godown."""

    def load(self, booking):
        return waiting_load(*self.place, self.saved(booking))

    def leaves(self, booking, loaded=None, now=NOW, mark=None):
        """Marks a booking Out as its box does: `loaded` by the name of what loaded differently."""
        load = self.load(booking)
        # Also those that wait no more: another tap at the same moment can have marked them Out.
        by_name = {name_of(part): part.pk for part in self.rows(booking)}
        return mark_out(
            *self.place,
            booking.pk,
            self.person,
            mark=mark or load.mark,
            loaded={by_name[name]: pieces for name, pieces in (loaded or {}).items()},
            now=now,
        )

    def undo(self, booking, now=NOW, out=None):
        out = out or self.last_out(booking)
        return undo_out(*self.place, out.pk, self.person, now=now)

    def last_out(self, booking):
        return last_out(*self.place, booking)

    def outs(self, booking):
        outs = Out.objects.for_business(self.business).for_branch(self.branch)
        return list(outs.filter(booking=booking).order_by("made_at", "pk"))

    def parts(self, booking):
        """The pieces of each line and borrowed item, and those that are out, by name."""
        return {name_of(one): (one.pieces, one.pieces_out) for one in self.rows(booking)}

    def rows(self, booking):
        """Its lines and its borrowed items."""
        return [
            *BookingLine.objects.for_business(self.business).filter(booking=booking),
            *BorrowedItem.objects.for_business(self.business).filter(booking=booking),
        ]

    def assert_everything_agrees(self, now=NOW):
        """What stands on the lines, the loads that count, and what is held are one story."""
        place = dict(business=self.business, branch=self.branch)
        counted = OutLine.objects.for_business(self.business).filter(out__undone_at=None)
        for model, link in ((BookingLine, "line"), (BorrowedItem, "borrowed")):
            for one in model.objects.for_business(self.business).filter(**place):
                left = counted.filter(**{link: one}).aggregate(n=Sum("loaded"))["n"] or 0
                assert one.pieces_out == left, one
        bookings = {one.pk: one for one in Booking.objects.for_business(self.business)}
        for booking in bookings.values():
            parts = self.parts(booking).values()
            is_out = any(out for _pieces, out in parts)
            assert (booking.status == Status.OUT) == is_out, booking
        items = list(Item.objects.for_business(self.business))
        holds = holds_of(*self.place, items, now)
        for item in items:
            held = {(hold.booking, hold.kind): hold.pieces for hold in holds[item.pk]}
            lines = BookingLine.objects.for_business(self.business).filter(item=item)
            expected = {}
            for line in lines:
                if bookings[line.booking_id].status in HOLDING:
                    expected[line.booking_id, HoldKind.OUT] = line.pieces_out
                    expected[line.booking_id, HoldKind.BOOKED] = line.waiting
            assert held == {key: pieces for key, pieces in expected.items() if pieces}


def name_of(part):
    return part.item.name if isinstance(part, BookingLine) else part.name


@pytest.fixture
def yard(db):
    return Yard()


@pytest.fixture
def signed_in(client, yard):
    """Signs this browser in as a person of the yard with this role."""

    def sign_in(role=Role.GODOWN_MANAGER):
        member = MembershipFactory(branch=yard.branch, role=role)
        client.force_login(member.user)
        return member.user

    return sign_in
