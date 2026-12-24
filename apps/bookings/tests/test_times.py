"""The usual times of a booking, and how they move with its event (docs/rules/bookings.md)."""

from datetime import timedelta

import pytest

from apps.bookings.models import Booking
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.times import usual_times, with_moved_times


def test_book_4_the_times_are_filled_in_from_the_event():
    times = usual_times(on(20), on(20), NOW)

    assert (times.setup_at, times.loading_at) == (at(19, 16), at(19, 14))
    assert times.back_at == at(21, 11)
    assert not times.soonest


def test_book_4_the_pieces_are_back_the_day_after_the_last_day():
    assert usual_times(on(20), on(23), NOW).back_at == at(24, 11)


@pytest.mark.parametrize(
    ("now", "loading", "setup"),
    [
        pytest.param(at(12, 10, 20), at(12, 11), at(12, 13), id="an event tonight"),
        pytest.param(at(12, 10), at(12, 11), at(12, 13), id="a full hour is never the next one"),
        pytest.param(at(12, 10, 59), at(12, 11), at(12, 13), id="a minute before the hour"),
        pytest.param(at(11, 15, 30), at(11, 16), at(11, 18), id="the usual loading was at 2 PM"),
    ],
)
def test_book_24_a_loading_time_that_has_passed_becomes_the_next_full_hour(now, loading, setup):
    times = usual_times(on(12), on(12), now)

    assert (times.loading_at, times.setup_at, times.back_at) == (loading, setup, at(13, 11))
    assert times.soonest


@pytest.mark.parametrize("minute", [0, 10, 59])
def test_book_24_in_the_last_hour_of_the_day_it_is_the_last_minute_of_the_event_day(minute):
    # The next full hour is midnight, and by then the event is over (BOOK-5).
    times = usual_times(on(12), on(12), at(12, 23, minute))

    assert (times.loading_at, times.setup_at) == (at(12, 23, 59), at(13, 1, 59))
    assert (times.back_at, times.soonest) == (at(13, 11), True)


def test_book_24_a_loading_time_that_is_still_to_come_stays():
    times = usual_times(on(12), on(12), at(11, 13, 59))

    assert (times.loading_at, times.soonest) == (at(11, 14), False)


# When the event moves


def saved(first_day=20, last_day=21):
    return Booking(
        first_day=on(first_day),
        last_day=on(last_day),
        loading_at=at(19, 14),
        setup_at=at(19, 16),
        back_at=at(22, 11),
    )


def moved(**changes):
    times = with_moved_times(saved(), changes)
    return {name: times[name] for name in ("last_day", "loading_at", "setup_at", "back_at")}


def test_book_4_every_time_moves_with_the_event_by_the_same_number_of_days():
    assert moved(first_day=on(25)) == {
        "last_day": on(26),
        "loading_at": at(24, 14),
        "setup_at": at(24, 16),
        "back_at": at(27, 11),
    }
    assert moved(first_day=on(18))["loading_at"] == at(17, 14)


def test_book_4_a_time_that_was_typed_stays_as_it_was_typed():
    times = moved(first_day=on(25), loading_at=at(24, 9))

    assert times["loading_at"] == at(24, 9)
    assert times["setup_at"] == at(24, 16)


def test_book_4_the_time_back_moves_with_the_last_day():
    times = moved(last_day=on(23))

    assert times["back_at"] == at(24, 11)
    assert times["loading_at"] == at(19, 14)


def test_book_4_with_no_new_date_nothing_moves():
    assert with_moved_times(saved(), {"event": "Nikah"}) == {
        "event": "Nikah",
        "last_day": on(21),
        "loading_at": at(19, 14),
        "setup_at": at(19, 16),
        "back_at": at(22, 11),
    }
    assert moved(first_day=on(20))["back_at"] - at(22, 11) == timedelta(0)
