"""The health check (config/health.py): hosts and uptime monitors call it."""

from pathlib import Path

import pytest
from django.db import OperationalError, connection


@pytest.mark.django_db
def test_health_check_says_ok_when_the_database_answers(client):
    response = client.get("/health/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_health_check_says_unavailable_when_the_database_does_not_answer(
    client, monkeypatch, caplog
):
    def database_down(*args, **kwargs):
        raise OperationalError("connection refused")

    monkeypatch.setattr(connection, "cursor", database_down)

    response = client.get("/health/")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    # On a bad day the developer looks for this line in the log.
    (line,) = [record.message for record in caplog.records if record.name == "config.health"]
    runbook = Path(__file__).resolve().parent.parent / "docs/RUNBOOK.md"
    assert f"`{line}`" in runbook.read_text(encoding="utf-8")


@pytest.mark.django_db
def test_health_check_is_never_cached(client):
    response = client.get("/health/")

    assert "no-store" in response["Cache-Control"]


@pytest.mark.django_db
def test_health_check_answers_only_a_read(client):
    assert client.post("/health/").status_code == 405
