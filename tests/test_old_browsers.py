"""The oldest phone and laptop that work (docs/DESIGN.md, Devices and their users): the styles have
an answer for a browser that does not know their newest parts, and one that is too old says so.
What a person then sees: tests/e2e/test_old_browsers.py."""

import re

import pytest
from django.conf import settings

STYLES = [
    *settings.BASE_DIR.glob("static/css/*.css"),
    *settings.BASE_DIR.glob("apps/*/static/*/*.css"),
]
TOKENS = (settings.BASE_DIR / "static/css/tokens.css").read_text(encoding="utf-8")
#: The oldest versions with everything the app needs. The same in every place that names them.
OLDEST = {"iOS": "15.4", "Chrome": "106"}


def tokens_in(block):
    """Each token of a block of styles with its value, on one line."""
    pairs = re.findall(r"^ +(--[\w-]+):([^;]+);", block, re.MULTILINE)
    return {name: " ".join(value.split()) for name, value in pairs}


def fallback_for(what):
    """The tokens for a browser that does not know this."""
    [block] = re.findall(rf"@supports not \({re.escape(what)}\) \{{\n(.+?)\n  \}}\n", TOKENS, re.S)
    return tokens_in(block)


def test_every_colour_has_its_light_one_for_a_browser_that_does_not_know_light_dark():
    """An iPhone 8 stays at iOS 16, and Windows 7 at Chrome 109: every colour was gone there."""
    every = tokens_in(TOKENS.split("@supports")[0])
    # The light colour is the first of the two, and may hold a list of its own, like rgb(0 0 0).
    pair = re.compile(r"light-dark\(((?:[^(),]|\([^)]*\))+), (?:[^(),]|\([^)]*\))+\)")
    light = {name: pair.sub(r"\1", value) for name, value in every.items() if "light-dark" in value}

    assert light
    assert fallback_for("color: light-dark(red, red)") == light
    # The shade behind an open box takes no token from the page there, so the list names it too.
    opening = TOKENS.split("@supports not (color: light-dark(red, red)) {")[1].split("--color")[0]
    assert opening.split() == [":root,", "::backdrop", "{", "color-scheme:", "light;"]


def test_every_height_of_the_screen_has_one_for_a_browser_that_does_not_know_dvh():
    """An Android 6 phone stays at Chrome 106: the top of a long box was out of reach there."""
    every = tokens_in(TOKENS.split("@supports")[0])
    heights = {name: value.replace("dvh", "vh") for name, value in every.items() if "dvh" in value}

    assert heights
    assert fallback_for("height: 1dvh") == heights


@pytest.mark.parametrize("path", STYLES, ids=lambda path: path.name)
def test_no_other_style_uses_what_only_the_tokens_have_an_answer_for(path):
    """So the answer for an old browser stays in one place."""
    if path.name != "tokens.css":
        assert not re.search(r"light-dark\(|\d[sdl]vh\b", path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", STYLES, ids=lambda path: path.name)
def test_every_subgrid_has_columns_of_its_own_before_it(path):
    """Chrome knows subgrid only from 117 on."""
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]

    for place, line in enumerate(lines):
        if line == "grid-template-columns: subgrid;":
            assert lines[place - 1].startswith("grid-template-columns: ")


@pytest.mark.parametrize("path", STYLES, ids=lambda path: path.name)
def test_what_an_answer_brings_is_never_hidden_by_not_has(path):
    """An iPhone older than iOS 18.2 never looked at :not(:has()) again: the customers that a search
    found stayed out of sight, and no estimate could be made. A ticked box is seen by all."""
    style = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    asked = re.findall(r":not\(:has\((.+?)\)\)", style)

    assert [what for what in asked if ":checked" not in what and "aria-busy" not in what] == []


@pytest.mark.parametrize("address", ["/sign-in/", "/no-such-page/"])
def test_every_page_holds_the_words_for_a_browser_that_is_too_old(client, db, address):
    """First on the page, and hidden: only the styles of a browser that is too old show them."""
    body = client.get(address).content.decode().split("<body>")[1]
    words = body.split("</div>")[0]

    assert words.lstrip().startswith('<div class="too-old" hidden>')
    assert "This browser is too old for RentalOS." in words
    for browser, version in OLDEST.items():
        assert f"{browser} {version} or newer" in words


@pytest.mark.parametrize("name", ["README.md", "docs/DESIGN.md", "docs/RUNBOOK.md"])
def test_every_document_names_the_same_oldest_versions(name):
    text = " ".join((settings.BASE_DIR / name).read_text(encoding="utf-8").split())

    for browser, version in OLDEST.items():
        assert f"{browser} {version}" in text
        # And no other one as the oldest.
        assert set(re.findall(rf"{browser} ([\d.]+) or newer", text)) <= {version}
