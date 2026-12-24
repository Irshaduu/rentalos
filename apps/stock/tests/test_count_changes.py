"""How a count changes (docs/rules/stock.md, The count)."""

import threading
import uuid
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.businesses.tests.factories import BranchFactory, GodownFactory
from apps.core.tests.at_once import at_once, wait_for_a_lock
from apps.stock.availability import ShortDay
from apps.stock.holds import HoldKind
from apps.stock.models import PICKED_IN, PICKED_OUT, WHY_IN, WHY_OUT, Why
from apps.stock.selectors import count_changes, look_at_count, pieces_owned
from apps.stock.services import LeavesShort, change_count, lock_items
from apps.stock.tests.factories import (
    CountChangeFactory,
    ItemFactory,
    item_with,
)
from apps.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def item(branch):
    return item_with(48, branch)


@pytest.fixture
def change(business, branch, person, item):
    def send(pieces, why, key=None, **more):
        return change_count(
            business,
            branch,
            key or uuid.uuid7(),
            person,
            **{"item": item, "pieces": pieces, "why": why} | more,
        )

    return send


@pytest.fixture
def owned(business, branch, item):
    return lambda: pieces_owned(business, branch, [item])[item.pk]


def test_stock_6_the_pieces_owned_are_the_sum_of_the_changes(change, owned):
    change(12, Why.BOUGHT)
    change(5, Why.BROKEN)
    change(1, Why.FOUND)

    assert owned() == 48 + 12 - 5 + 1


def test_stock_6_the_count_never_goes_below_zero(change, owned):
    with pytest.raises(ValidationError) as refused:
        change(49, Why.LOST)

    assert refused.value.message_dict == {
        "pieces": ["In the godown now: 48. You cannot take out more."]
    }
    assert owned() == 48


def test_stock_7_a_change_keeps_how_many_why_who_when_and_a_note(change, person, item):
    before = timezone.now()

    saved, saved_now = change(5, Why.BROKEN, note="  Fell  while loading ")

    saved.refresh_from_db()
    assert saved_now
    assert (saved.item, saved.pieces, saved.why) == (item, -5, "broken")
    assert (saved.made_by, saved.note) == (person, "Fell while loading")
    assert before <= saved.made_at <= timezone.now()


def test_stock_7_the_reasons_a_person_picks_are_the_ones_of_the_rule():
    assert [str(why.label) for why in PICKED_IN] == ["Bought new", "Found in a count"]
    assert [str(why.label) for why in PICKED_OUT] == [
        "Broken or worn out",
        "Lost",
        "Counted fewer",
    ]


def test_stock_7_every_reason_goes_one_way():
    assert sorted([*WHY_IN, *WHY_OUT]) == sorted(Why)


@pytest.mark.parametrize(
    "why", [Why.FIRST, Why.CHARGED, Why.BILL_CANCELLED, Why.CAME_BACK, "stolen"]
)
def test_stock_7_nobody_picks_a_reason_of_the_system(change, why):
    with pytest.raises(ValueError, match="not a reason a person picks"):
        change(1, why)


@pytest.mark.parametrize("why", [Why.BOUGHT, Why.LOST])
@pytest.mark.parametrize("pieces", [0, -3])
def test_stock_7_a_change_is_of_one_piece_or_more(change, owned, why, pieces):
    with pytest.raises(ValidationError):
        change(pieces, why)

    assert owned() == 48


@pytest.mark.parametrize(
    ("why", "pieces"),
    [(Why.BOUGHT, -1), (Why.BOUGHT, 0), (Why.LOST, 1), (Why.LOST, 0), ("stolen", -1)],
)
def test_stock_7_postgresql_refuses_pieces_that_go_the_wrong_way(branch, why, pieces):
    with pytest.raises(IntegrityError, match="goes_its_way"), transaction.atomic():
        CountChangeFactory(branch=branch, why=why, pieces=pieces)


def test_stock_7_the_same_form_sent_twice_counts_once(change, owned):
    key = uuid.uuid7()

    first, saved_now = change(5, Why.LOST, key)
    second, saved_again = change(5, Why.LOST, key)

    assert (saved_now, saved_again, second) == (True, False, first)
    assert owned() == 43


def test_stock_7_a_repeat_is_never_refused_for_the_pieces_it_took_itself(change, owned):
    key = uuid.uuid7()
    change(48, Why.LOST, key)

    assert change(48, Why.LOST, key)[1] is False
    assert owned() == 0


def test_stock_7_the_godown_is_one_of_the_same_branch(business, branch, item):
    elsewhere = GodownFactory(branch=BranchFactory(business=business))

    with pytest.raises(IntegrityError, match="same_branch"), transaction.atomic():
        CountChangeFactory(branch=branch, item=item, godown=elsewhere)
        connection.check_constraints()


def test_stock_7_an_item_of_another_business_is_not_found(change):
    with pytest.raises(Http404):
        change(5, Why.BOUGHT, item=ItemFactory())


def test_stock_8_a_change_is_put_right_by_the_opposite_one(change, owned):
    wrong, _saved_now = change(5, Why.BOUGHT)
    change(5, Why.FEWER, note="Typed twice")

    assert owned() == 48
    with pytest.raises(TypeError, match="written once"):
        wrong.save()
    with pytest.raises(TypeError, match="written once"):
        wrong.delete()


@pytest.mark.parametrize("kind", [HoldKind.OUT, HoldKind.MISSING, HoldKind.BROKEN])
def test_stock_9_pieces_that_are_not_in_the_godown_cannot_be_taken_out(
    change, owned, item, hold_pieces, kind
):
    hold_pieces(item, 40, kind)

    with pytest.raises(ValidationError) as refused:
        change(9, Why.LOST)
    assert refused.value.message_dict == {
        "pieces": ["In the godown now: 8. You cannot take out more."]
    }

    change(8, Why.LOST)
    assert owned() == 40


def test_stock_9_the_refusal_writes_its_count_like_every_other(change, branch):
    with pytest.raises(ValidationError) as refused:
        change(1501, Why.LOST, item=item_with(1500, branch))

    assert refused.value.messages == ["In the godown now: 1,500. You cannot take out more."]


def test_stock_9_pieces_can_be_added_while_others_are_out(change, owned, item, hold_pieces):
    hold_pieces(item, 48)

    change(5, Why.BOUGHT)

    assert owned() == 53


def test_stock_10_booked_pieces_can_be_taken_out_once_the_person_was_warned(
    change, owned, item, hold_pieces
):
    hold_pieces(item, 48, HoldKind.BOOKED)

    with pytest.raises(LeavesShort) as stopped:
        change(3, Why.BROKEN)
    assert stopped.value.look.short == ShortDay(timezone.localdate(), 3)
    assert owned() == 48

    change(3, Why.BROKEN, warned=True)
    assert owned() == 45


@pytest.fixture
def look(business, branch, item):
    now = timezone.now()

    def ask(pieces, taking=True):
        return look_at_count(business, branch, item, pieces=pieces, taking=taking, now=now)

    return ask


def test_stock_10_the_look_names_the_first_short_day_before_the_save(look, item, hold_pieces):
    loading = timezone.now() + timedelta(days=9)
    hold_pieces(item, 46, HoldKind.BOOKED, starts=loading, ends=loading + timedelta(days=2))

    assert look(2).short is None
    assert look(5).short == ShortDay(timezone.localdate(loading), 3)
    assert look(5).after == 43
    assert not look(5).too_many


def test_stock_10_the_look_never_warns_for_pieces_that_come_in(look, item, hold_pieces):
    hold_pieces(item, 60, HoldKind.BOOKED)

    assert look(5, taking=False).short is None
    assert look(5, taking=False).after == 53


def test_stock_10_the_look_before_a_number_is_typed_says_nothing(look, item, hold_pieces):
    hold_pieces(item, 60, HoldKind.BOOKED)

    assert (look(0).short, look(0).after, look(0).too_many) == (None, 48, False)


def test_stock_9_the_look_says_when_there_are_too_many(look, item, hold_pieces):
    hold_pieces(item, 40)

    assert not look(8).too_many
    assert look(9).too_many
    assert look(60).after == 0
    assert look(9).standing.in_godown == 8


def test_stock_11_the_changes_come_newest_first_with_the_pieces_after_each(
    business, branch, item, change
):
    change(12, Why.BOUGHT)
    # Another item's change, in between, is not in this list and counts for nothing in it.
    item_with(7, branch)
    change(5, Why.BROKEN)

    rows = count_changes(business, branch, item)

    assert [(row.change.pieces, row.after) for row in rows] == [(-5, 55), (12, 60), (48, 48)]


def test_stock_11_a_longer_history_makes_no_more_queries(
    business, branch, item, change, django_assert_num_queries
):
    for _ in range(3):
        change(1, Why.BOUGHT)

    with django_assert_num_queries(1):
        for row in count_changes(business, branch, item):
            assert row.change.made_by.username


# transaction=True: two saves need a real commit to meet.


@pytest.fixture
def two_people(transactional_db):
    """Sends the same change from two people at the same moment."""
    branch = GodownFactory().branch
    people = [UserFactory(), UserFactory()]

    def send(item, pieces, why):
        def by(person):
            return lambda: change_count(
                branch.business, branch, uuid.uuid7(), person, item=item, pieces=pieces, why=why
            )

        answers = at_once(*[by(person) for person in people])
        owned = pieces_owned(branch.business, branch, [item])[item.pk]
        return [answer for answer in answers if isinstance(answer, Exception)], owned

    return branch, send


@pytest.mark.django_db(transaction=True)
def test_stock_12_two_people_never_take_the_same_pieces_out(two_people):
    branch, send = two_people

    # Which one comes first is left to chance, so a few pairs run.
    for _ in range(3):
        refused, owned = send(item_with(5, branch), 3, Why.LOST)

        assert [list(one.message_dict) for one in refused] == [["pieces"]]
        assert owned == 2


@pytest.mark.django_db(transaction=True)
def test_stock_12_two_changes_that_both_fit_both_count(two_people):
    branch, send = two_people

    assert send(item_with(5, branch), 3, Why.BOUGHT) == ([], 11)


@pytest.mark.django_db(transaction=True)
def test_stock_10_a_save_that_waited_for_another_one_still_warns(change, owned, item, hold_pieces):
    hold_pieces(item, 40, HoldKind.BOOKED)
    taken = threading.Event()

    def take_slowly():
        with transaction.atomic():
            change(5, Why.LOST)
            taken.set()
            wait_for_a_lock()

    def take_meanwhile():
        taken.wait(timeout=10)
        return change(5, Why.LOST)

    first, second = at_once(take_slowly, take_meanwhile)

    # Each alone leaves enough. The second one sees the first, and is stopped.
    assert first is None
    assert isinstance(second, LeavesShort)
    assert second.look.short.pieces == 2
    assert owned() == 43


def test_avail_16_items_are_locked_in_one_order(business):
    items = [ItemFactory(business=business) for _ in range(3)]
    keys = [item.pk for item in items]

    with CaptureQueriesContext(connection) as queries:
        locked = lock_items(business, [keys[2], keys[0], keys[1], keys[0]])

    assert list(locked) == sorted(keys)
    (query,) = queries.captured_queries
    assert 'ORDER BY "stock_item"."id" ASC FOR NO KEY UPDATE' in query["sql"]


def test_avail_16_an_item_of_another_business_is_never_locked(business):
    with pytest.raises(Http404):
        lock_items(business, [ItemFactory(business=business).pk, ItemFactory().pk])
