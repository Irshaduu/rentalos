"""A lower app asks, and the apps above it answer (apps/core/sources.py, ADR-0021)."""

import pytest

from apps.core.sources import Sources


def booked(item):
    return [f"{item} booked"]


def missing(item):
    return [f"{item} missing", f"{item} broken"]


def test_every_source_answers_in_the_order_it_was_added():
    sources = Sources()
    sources.add(booked)
    sources.add(missing)

    answers = [answer for source in sources for answer in source("Chafing dish")]

    assert answers == ["Chafing dish booked", "Chafing dish missing", "Chafing dish broken"]


def test_a_list_with_no_source_yet_has_no_answers():
    assert list(Sources()) == []


def test_a_source_is_never_added_twice_or_its_pieces_would_be_held_twice():
    sources = Sources()
    sources.add(booked)

    with pytest.raises(ValueError, match="booked is a source of this list already"):
        sources.add(booked)

    assert list(sources) == [booked]


def test_two_lists_never_share_their_sources():
    first, second = Sources(), Sources()
    first.add(booked)

    assert list(second) == []
