"""Shared by the tests of the godown."""

import uuid
from collections import Counter

import pytest
from django.db.models import Sum

from apps.bookings.models import HOLDING, Booking, BookingLine, BorrowedItem, Status
from apps.bookings.selectors import waiting_load
from apps.bookings.tests.conftest import NOW, Office
from apps.godown.models import (
    GivenBack,
    GonePieces,
    GoneStep,
    Out,
    OutLine,
    ReturnCheck,
    ReturnLine,
    Step,
)
from apps.godown.selectors import (
    Counted,
    came_back_of,
    gone_of,
    last_check,
    last_out,
    load_to_count,
    to_give_back,
)
from apps.godown.services import (
    came_back,
    check_return,
    give_back,
    mark_out,
    undo_came_back,
    undo_out,
)
from apps.stock.holds import HoldKind, holds_of
from apps.stock.models import Item
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory


class Yard(Office):
    """The office, with the loads that leave its godown and come back."""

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

    # What comes back

    def counts(self, booking, differs=None):
        """The count of everything that is out: all back, but for these, by name: (back, broken)."""
        found = {}
        for part in load_to_count(*self.place, self.saved(booking)).parts:
            back, broken = (differs or {}).get(name_of(part), (part.pieces_out, 0))
            found[part.pk] = Counted(part.pieces_out, back, broken)
        return found

    def counted(self, booking, differs=None, now=NOW, *, key=None, after=None, counts=None):
        """Saves the return check as its page does."""
        load = load_to_count(*self.place, self.saved(booking))
        return check_return(
            *self.place,
            booking.pk,
            key or uuid.uuid7(),
            self.person,
            counts=self.counts(booking, differs) if counts is None else counts,
            after=load.after if after is None else after,
            now=now,
        )

    def last_check(self, booking):
        return last_check(*self.place, booking)

    def gone(self, booking, **more):
        """What is open of its missing and broken pieces: {(name, kind): pieces}."""
        rows = gone_of(*self.place, booking, **more).rows
        return {(one.name, one.kind): one.pieces for one in rows}

    def charged(self, booking):
        """What its final bill charged, less what was found since: {(name, kind): pieces}."""
        rows = gone_of(*self.place, booking).charged
        return {(one.name, one.kind): one.pieces for one in rows}

    def charged_row(self, booking, name):
        rows = gone_of(*self.place, booking).charged
        return next(one.row for one in rows if (one.name, one.kind) == (name, "missing"))

    def missing_row(self, booking, name):
        rows = gone_of(*self.place, booking).rows
        return next(one.row for one in rows if (one.name, one.kind) == (name, "missing"))

    def came_back(self, booking, name, *, whole=0, broken=0, now=NOW, key=None, row=None):
        row = row or self.missing_row(booking, name)
        key = key or uuid.uuid7()
        return came_back(*self.place, row.pk, key, self.person, whole=whole, broken=broken, now=now)

    def undo_came_back(self, step, now=NOW):
        return undo_came_back(*self.place, step.pk, self.person, now=now)

    def times_back(self, booking):
        """What was marked as come back later, one for each save."""
        return came_back_of(*self.place, booking)

    def borrowed(self, booking, name):
        return next(one for one in self.rows(booking) if name_of(one) == name)

    def give_back(self, booking, name, pieces, now=NOW, key=None):
        borrowed = self.borrowed(booking, name)
        return give_back(
            *self.place, borrowed.pk, key or uuid.uuid7(), self.person, pieces=pieces, now=now
        )

    def owed(self, booking):
        """The borrowed pieces that their owner waits for, by name."""
        waiting = to_give_back(*self.place, count__booking=booking)
        return {one.borrowed.name: one.pieces for one in waiting if one.pieces}

    # One story

    def slow_count(self, booking):
        """What is missing and broken of each part, open or charged, and how many whole pieces came
        back, counted by hand from every row there is: the second opinion on the selectors."""
        of_us = {"business": self.business}
        checks = ReturnCheck.objects.for_business(self.business).filter(booking=booking)
        last = [check for check in checks if check.replaced_at is None]
        assert len(last) <= 1, "two counts count"
        missing, broken, whole = Counter(), Counter(), Counter()
        for line in ReturnLine.objects.filter(**of_us, count__in=last):
            missing[line.part.pk] += line.sent - line.back
            broken[line.part.pk] += line.broken
            whole[line.part.pk] += line.back - line.broken
        # The rows of what is gone say the same as the count itself.
        for kind, found in (("missing", missing), ("broken", broken)):
            rows = GonePieces.objects.filter(**of_us, count__in=last, kind=kind)
            assert {row.part.pk: row.pieces for row in rows} == dict(+found)
        for step in GoneStep.objects.filter(**of_us, gone__count__booking=booking):
            if step.undone_at:
                continue
            assert step.gone.count in last, "a count was replaced, and its step still counts"
            if step.step == Step.CHARGED:
                continue
            part = step.gone.part.pk
            missing[part] -= step.pieces
            is_whole = step.step in (Step.CAME_BACK_WHOLE, Step.FOUND)
            (whole if is_whole else broken)[part] += step.pieces
        for found in (missing, broken, whole):
            assert all(pieces >= 0 for pieces in found.values())
        return missing, broken, whole

    def assert_everything_agrees(self, now=NOW):
        """What stands on the lines, the loads and the counts that count, and what is held are one
        story."""
        place = dict(business=self.business, branch=self.branch)
        counted = OutLine.objects.for_business(self.business).filter(out__undone_at=None)
        for model, link in ((BookingLine, "line"), (BorrowedItem, "borrowed")):
            for one in model.objects.for_business(self.business).filter(**place):
                left = counted.filter(**{link: one}).aggregate(n=Sum("loaded"))["n"] or 0
                assert one.pieces_out == left, one
        bookings = {one.pk: one for one in Booking.objects.for_business(self.business)}
        for booking in bookings.values():
            parts = self.parts(booking).values()
            has_left = any(out for _pieces, out in parts)
            assert (booking.status in (Status.OUT, Status.BACK, Status.BILLED)) == has_left, booking
        slow = {key: self.slow_count(booking) for key, booking in bookings.items()}
        self._assert_what_is_gone_agrees(bookings, slow)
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
                # What was charged left the stock, so nothing holds it any more.
                if bookings[line.booking_id].status == Status.BILLED:
                    continue
                missing, broken, _whole = slow[line.booking_id]
                expected[line.booking_id, HoldKind.MISSING] = missing[line.pk]
                expected[line.booking_id, HoldKind.BROKEN] = broken[line.pk]
            assert held == {key: pieces for key, pieces in expected.items() if pieces}

    def _assert_what_is_gone_agrees(self, bookings, slow):
        for key, booking in bookings.items():
            missing, broken, whole = slow[key]
            gone = gone_of(*self.place, booking)
            is_billed = booking.status == Status.BILLED
            # All of it is open until the final bill, and all of it charged after it.
            assert not (gone.rows if is_billed else gone.charged)
            rows = {
                (one.row.part.pk, one.kind): one.pieces
                for one in (gone.charged if is_billed else gone.rows)
            }
            expected = {(part, "missing"): pieces for part, pieces in missing.items()}
            expected |= {(part, "broken"): pieces for part, pieces in broken.items()}
            assert rows == {key: pieces for key, pieces in expected.items() if pieces}
            given = Counter()
            for time in GivenBack.objects.for_business(self.business).filter(undone_at=None):
                given[time.borrowed_id] += time.pieces
            for one in to_give_back(*self.place, count__booking=booking):
                assert one.pieces == whole[one.borrowed.pk] - given[one.borrowed.pk] >= 0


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
