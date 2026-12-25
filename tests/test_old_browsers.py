"""Phones and laptops that stay at an old browser: what the styles must not lean on."""

import re

import pytest
from django.conf import settings

STYLES = [
    *settings.BASE_DIR.glob("static/css/*.css"),
    *settings.BASE_DIR.glob("apps/*/static/*/*.css"),
]


@pytest.mark.parametrize("path", STYLES, ids=lambda path: path.name)
def test_what_an_answer_brings_is_never_hidden_by_not_has(path):
    """An iPhone older than iOS 18.2 never looked at :not(:has()) again: the customers that a search
    found stayed out of sight, and no estimate could be made. A ticked box is seen by all."""
    style = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    asked = re.findall(r":not\(:has\((.+?)\)\)", style)

    assert [what for what in asked if ":checked" not in what and "aria-busy" not in what] == []
