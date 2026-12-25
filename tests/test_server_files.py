"""The files a server is made from (ADR-0026), held to the files that say the same thing."""

import re
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.test import Client

from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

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


def test_code_of_others_in_ci_and_before_a_commit_is_held_to_its_commit():
    """A version's name can be moved to other code, with no change in this repo."""
    used = [
        found
        for file in (ROOT / ".github").rglob("*.yml")
        for found in re.findall(
            r"uses: ([^.\s]\S+.*)$", file.read_text(encoding="utf-8"), re.MULTILINE
        )
    ]
    hooks = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    used += re.findall(r"^    rev: (.+)$", hooks, re.MULTILINE)

    assert len(used) > 1
    assert [one for one in used if not re.search(r"\b[0-9a-f]{40} # v[\d.]+$", one)] == []


def test_the_checks_before_a_commit_have_the_ruff_of_the_project():
    assert in_file(".pre-commit-config.yaml", r"^    rev: \w+ # v([\d.]+)$") == in_file(
        "uv.lock", r'^name = "ruff"\nversion = "([\d.]+)"$'
    )


def test_the_nightly_copy_is_made_with_the_databases_own_version():
    """An older pg_dump refuses a newer database, and one of another version is never tried."""
    version = in_file("deploy/backup/Dockerfile", r"^FROM postgres:(\d+)\.\d+-")
    databases = re.findall(
        r'postgresMajorVersion: "(\d+)"', (ROOT / "render.yaml").read_text(encoding="utf-8")
    )

    assert set(databases) == {version}
    assert in_file(".github/actions/postgres/action.yml", r"library/postgres:(\d+)\"") == version


def test_git_never_takes_a_copy_of_the_database_or_its_key():
    """The repo is public. The runbook asks for both files outside it, and one of them may still
    end up here."""
    runbook = (ROOT / "docs/RUNBOOK.md").read_text(encoding="utf-8")
    key = re.search(r"age-keygen -o ~/(\S+?)`", runbook)[1]
    copy = re.search(r"restore\.sh ~/(\S+)", runbook)[1]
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


def test_the_image_keeps_few_stores_of_memory():
    """Without it, papers and big photos at one moment come to the edge of the plan's memory.
    Measured with the image in CI (ADR-0026)."""
    assert in_file("Dockerfile", r"^(?:ENV)? +MALLOC_ARENA_MAX=(\d+) ") == "2"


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


def test_the_runbook_says_where_each_typed_value_comes_from():
    """On the first day a person types them all, and a missing one stops the server."""
    runbook = (ROOT / "docs/RUNBOOK.md").read_text(encoding="utf-8")
    told = (ROOT / "render.yaml").read_text(encoding="utf-8")
    typed = set(re.findall(r"- key: (\w+)\n\s+sync: false", told))

    assert "BACKUP_BUCKET" in typed
    assert {name for name in typed if f"`{name}`" not in runbook} == set()


def test_the_runbook_makes_a_new_database_with_the_names_of_the_file():
    """What the host makes up for an empty box can never be changed, and the file says another one
    at the next Manual sync."""
    runbook = (ROOT / "docs/RUNBOOK.md").read_text(encoding="utf-8")
    [made] = re.findall(r"New, Postgres\. (.+?)\*\*It costs", runbook, re.DOTALL)
    database = in_file("render.yaml", r"^    databaseName: (\w+)$")
    user = in_file("render.yaml", r"^    user: (\w+)$")

    assert f"Database `{database}`, User `{user}`" in made


def test_the_runbook_explains_what_the_nightly_copy_says():
    """An email of the host is all that a person has then. What the tools say is held where the
    copy is tried (tests/image/try_backup.py)."""
    runbook = (ROOT / "docs/RUNBOOK.md").read_text(encoding="utf-8")
    [told] = re.findall(r"^## The nightly copy failed$(.+?)^## ", runbook, re.M | re.S)
    script = (ROOT / "deploy/backup/backup.sh").read_text(encoding="utf-8")
    tried = (ROOT / "tests/image/try_backup.py").read_text(encoding="utf-8")

    for words in ("No copy was made.", "Kept "):
        assert words in script and words in told
    for words in ("password authentication failed", "Forbidden", "recipient"):
        assert f'"{words}")' in tried and f"`{words}`" in told


@pytest.mark.django_db
def test_the_lines_the_runbook_types_in_the_shell_work(capsys, settings):
    """They name our own code, and on a bad day somebody pastes them as they are."""
    runbook = (ROOT / "docs/RUNBOOK.md").read_text(encoding="utf-8")
    lines = re.findall(r'^ *uv run .* shell --verbosity 0 --command "(.+)"$', runbook, re.MULTILINE)
    everybody_out, count, sign_out = lines
    owner = MembershipFactory(role=Role.OWNER, user__email="anjali@example.com").user
    phone = Client()
    phone.force_login(owner)
    session = Session.objects.get()

    exec(count, {})  # noqa: S102
    assert capsys.readouterr().out == "0 0\n"
    assert phone.get("/").status_code == 200

    exec(sign_out, {})  # noqa: S102
    assert capsys.readouterr().out == "Signed out everywhere\n"
    assert phone.get("/").status_code == 302

    # A restore brings back the database from before that, and with it the lost phone.
    owner.save(update_fields=["password"])
    session.save()
    phone.cookies[settings.SESSION_COOKIE_NAME] = session.pk
    assert phone.get("/").status_code == 200

    exec(everybody_out, {})  # noqa: S102
    assert capsys.readouterr().out == "Everybody is signed out\n"
    assert phone.get("/").status_code == 302


@pytest.mark.django_db
def test_sign_35_the_runbook_leads_the_developer_into_the_admin(monkeypatch):
    """Nobody has an account for it on a new server, so the setting alone opens a locked door."""
    runbook = (ROOT / "docs/RUNBOOK.md").read_text(encoding="utf-8")
    assert "uv run python manage.py createsuperuser" in runbook

    # What a person types there: a username, and no email.
    monkeypatch.setattr("builtins.input", lambda asked: "" if "Email" in asked else "developer")
    monkeypatch.setattr("getpass.getpass", lambda *asked: "a long made-up password")
    call_command("createsuperuser", stdin=Mock(isatty=lambda: True), verbosity=0)

    developer = Client()
    sent = {"username": "developer", "password": "a long made-up password"}
    developer.post("/admin/login/", sent)
    assert developer.get("/admin/users/user/").status_code == 200
