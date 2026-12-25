"""config/env.py: settings come from the environment, or from a local .env file."""

import os
import re
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.env import env, load_env_file


@pytest.fixture(autouse=True)
def empty_environment(monkeypatch):
    """Each test starts with an empty environment; the real one comes back afterwards."""
    monkeypatch.setattr(os, "environ", {})


def test_a_set_value_is_returned():
    os.environ["DB_NAME"] = "rentalos"
    assert env("DB_NAME") == "rentalos"


def test_a_missing_required_value_stops_start_up():
    with pytest.raises(ImproperlyConfigured, match="DB_PASSWORD"):
        env("DB_PASSWORD")


def test_an_empty_required_value_stops_start_up():
    os.environ["DB_PASSWORD"] = ""
    with pytest.raises(ImproperlyConfigured, match="DB_PASSWORD"):
        env("DB_PASSWORD")


def test_a_missing_value_says_where_its_name_stands_on_a_server_too():
    """.env.example is for a developer's machine, and names nothing that only a server needs."""
    with pytest.raises(ImproperlyConfigured, match=r"render\.yaml.+\.env\.example"):
        env("ALLOWED_HOSTS")


def test_the_default_is_used_when_the_value_is_missing():
    assert env("DB_PORT", default="5432") == "5432"


def test_the_env_file_fills_values_and_skips_comments_and_blank_lines(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# a comment\n\nDB_NAME=rentalos\nDB_HOST = localhost \n", encoding="utf-8")
    load_env_file(env_file)
    assert os.environ["DB_NAME"] == "rentalos"
    assert os.environ["DB_HOST"] == "localhost"
    assert "# a comment" not in os.environ


def test_a_byte_order_mark_at_the_start_of_the_env_file_is_ignored(tmp_path):
    # Windows PowerShell 5.1 saves text files with one.
    env_file = tmp_path / ".env"
    env_file.write_text("DJANGO_SECRET_KEY=abc\n", encoding="utf-8-sig")
    load_env_file(env_file)
    assert os.environ["DJANGO_SECRET_KEY"] == "abc"


def test_a_real_environment_value_wins_over_the_env_file(tmp_path):
    os.environ["DB_HOST"] = "db.server"
    env_file = tmp_path / ".env"
    env_file.write_text("DB_HOST=localhost\n", encoding="utf-8")
    load_env_file(env_file)
    assert os.environ["DB_HOST"] == "db.server"


def test_a_missing_env_file_is_not_an_error(tmp_path):
    load_env_file(tmp_path / "no-such-file")
    assert "DB_NAME" not in os.environ


def test_the_example_names_every_setting_of_a_developers_machine():
    """Someone new copies .env.example and fills it in. A name that is missing stops the start."""
    root = Path(__file__).resolve().parent.parent
    base = (root / "config/settings/base.py").read_text(encoding="utf-8")
    example = (root / ".env.example").read_text(encoding="utf-8")
    needed = re.findall(r"""\benv\(\s*["'](\w+)""", base)

    assert "DB_NAME" in needed
    assert [name for name in needed if f"\n{name}=" not in example] == []
