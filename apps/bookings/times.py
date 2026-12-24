"""The times of a booking: the usual ones, worked out from the event (BOOK-4, BOOK-24).

Plain functions with no database. Every time is a whole minute, in India time.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

#: The setup is on the day before the event.
USUAL_SETUP = time(16, 0)
LOADING_BEFORE_SETUP = timedelta(hours=2)
#: The pieces are back on the day after the event.
USUAL_BACK = time(11, 0)
#: The latest a load can leave on a day.
LAST_MINUTE = time(23, 59)

A_DAY = timedelta(days=1)


@dataclass(frozen=True)
class Times:
    loading_at: datetime
    setup_at: datetime
    back_at: datetime
    #: The usual loading time has passed already, so these are the soonest that can be. The page
    #: shows them open, so the office sees them (BOOK-24).
    soonest: bool = False


def usual_times(first_day, last_day, now):
    """The times that a new estimate opens with. The office can change each (BOOK-4)."""
    setup_at = _at(first_day - A_DAY, USUAL_SETUP)
    loading_at = setup_at - LOADING_BEFORE_SETUP
    if soonest := loading_at < now:
        # In India time: an hour begins there at half past the hour of UTC.
        this_hour = timezone.localtime(now).replace(minute=0, second=0, microsecond=0)
        # In the last hour of the event's day the next one is midnight, after the event (BOOK-5).
        loading_at = min(this_hour + timedelta(hours=1), _at(first_day, LAST_MINUTE))
        setup_at = loading_at + LOADING_BEFORE_SETUP
    return Times(
        loading_at=loading_at,
        setup_at=setup_at,
        back_at=_at(last_day + A_DAY, USUAL_BACK),
        soonest=soonest,
    )


def next_usual_back(now):
    """The usual time to come back, on the next day. A new time back opens with it, when the one
    before has passed."""
    return _at(timezone.localdate(now) + A_DAY, USUAL_BACK)


def with_moved_times(booking, changes):
    """The changes of a saved booking, and with them what moves with the event: when it goes to
    another date, every day and time goes with it by the same number of days (BOOK-4). What the
    person changed by hand stays as they typed it. The time back stands after the last day, so it
    moves with that one.
    """
    first_moved = changes.get("first_day", booking.first_day) - booking.first_day
    last_day = changes.get("last_day", booking.last_day + first_moved)
    moved = {
        "last_day": last_day,
        "loading_at": booking.loading_at + first_moved,
        "setup_at": booking.setup_at + first_moved,
        "back_at": booking.back_at + (last_day - booking.last_day),
    }
    return moved | changes


def whole_minute(moment):
    return moment.replace(second=0, microsecond=0)


def _at(day: date, clock: time):
    return timezone.make_aware(datetime.combine(day, clock))
