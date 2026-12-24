"""The files a server is made from (ADR-0026), held to the files that say the same thing."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def in_file(name, pattern):
    return re.search(pattern, (ROOT / name).read_text(encoding="utf-8"), re.MULTILINE)[1]


def test_the_image_has_the_python_of_the_laptop_and_the_uv_of_ci():
    python = (ROOT / ".python-version").read_text(encoding="utf-8").strip()

    assert in_file("Dockerfile", r"^FROM python:([\d.]+)-") == python
    assert in_file("Dockerfile", r"^FROM ghcr\.io/astral-sh/uv:([\d.]+)@") == in_file(
        ".github/workflows/ci.yml", r'^  UV_VERSION: "([\d.]+)"'
    )


@pytest.mark.parametrize("file", ["Dockerfile", "deploy/backup/Dockerfile"])
def test_a_tool_from_another_store_is_held_to_its_digest(file):
    """Its maker can put something else behind a version's name, with no change in this repo.
    Docker's own images (no store in the name) are left to their name on purpose: see the files."""
    images = re.findall(r"^FROM (\S+)", (ROOT / file).read_text(encoding="utf-8"), re.MULTILINE)
    tools = [image for image in images if "/" in image]

    assert tools
    assert [tool for tool in tools if not re.search(r":[\d.]+@sha256:[0-9a-f]{64}$", tool)] == []


def test_the_nightly_copy_is_made_with_the_databases_own_version():
    """An older pg_dump refuses a newer database, and one of another version is never tried."""
    version = in_file("deploy/backup/Dockerfile", r"^FROM postgres:(\d+)\.\d+-")
    databases = re.findall(
        r'postgresMajorVersion: "(\d+)"', (ROOT / "render.yaml").read_text(encoding="utf-8")
    )

    assert set(databases) == {version}
    assert in_file(".github/actions/postgres/action.yml", r"library/postgres:(\d+)\"") == version


def test_git_never_takes_a_copy_of_the_database_or_its_key():
    """The repo is public. The README asks for both files outside it, and one of them may still
    end up here."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    key = re.search(r"age-keygen -o ~/(\S+?)`", readme)[1]
    copy = re.search(r"restore\.sh ~/(\S+)", readme)[1]
    files = [key, "private-key.txt", copy, f"deploy/backup/{copy}"]

    ignored = subprocess.run(  # noqa: S603
        ["git", "check-ignore", *files],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
    )

    assert ignored.stdout.split() == files, ignored.stderr


def test_every_setting_of_the_nightly_copy_is_named_with_the_servers():
    script = (ROOT / "deploy/backup/backup.sh").read_text(encoding="utf-8")
    needed = re.search(r"^for name in (.+?); do$", script, re.MULTILINE | re.DOTALL)[1]
    told = (ROOT / "render.yaml").read_text(encoding="utf-8")

    for name in needed.replace("\\", "").split():
        assert f"- key: {name}\n" in told


def test_the_image_takes_only_the_files_that_are_named():
    """So no .env, no backup and no private file is ever in it."""
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    rules = [line for line in lines if line and not line.startswith("#")]
    taken = {rule.removeprefix("!") for rule in rules if rule.startswith("!")}

    assert rules[0] == "*"
    assert taken == {
        *("apps", "config", "static", "templates"),
        *(".python-version", "gunicorn.conf.py", "manage.py", "pyproject.toml", "uv.lock"),
    }


def test_no_secret_is_named_in_the_image():
    assert re.findall(r"^\s*ARG\b", (ROOT / "Dockerfile").read_text(encoding="utf-8"), re.M) == []


def test_every_setting_a_server_reads_is_named_with_the_servers():
    """Someone who changes the secret key in a hurry has only this file open."""
    settings = [ROOT / "config/settings" / name for name in ("base.py", "production.py")]
    read = "".join(path.read_text(encoding="utf-8") for path in settings)
    names = set(re.findall(r"""\benv\(\s*["'](\w+)""", read))
    told = (ROOT / "render.yaml").read_text(encoding="utf-8")

    assert {"DB_NAME", "DJANGO_ADMIN"} <= names
    assert {name for name in names if not re.search(rf"\b{name}\b", told)} == set()
