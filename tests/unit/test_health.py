from fastapi.testclient import TestClient

from eval_api import health
from eval_api.main import create_app


def _healthy_checks():
    return (
        ("mysql", lambda settings: None),
        ("redis", lambda settings: None),
        ("s3", lambda settings: None),
    )


def test_healthz_returns_ok_when_all_dependencies_are_healthy(monkeypatch):
    monkeypatch.setattr(health, "_CHECKS", _healthy_checks())

    with TestClient(create_app()) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "dependencies": {"mysql": "ok", "redis": "ok", "s3": "ok"},
    }


def test_healthz_alias_uses_same_checks(monkeypatch):
    monkeypatch.setattr(health, "_CHECKS", _healthy_checks())

    with TestClient(create_app()) as client:
        response = client.get("/api/healthz")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_healthz_returns_503_and_identifies_failed_dependency(monkeypatch):
    def fail_mysql(_settings):
        raise RuntimeError("password=must-not-leak host=mysql")

    monkeypatch.setattr(
        health,
        "_CHECKS",
        (
            ("mysql", fail_mysql),
            ("redis", lambda settings: None),
            ("s3", lambda settings: None),
        ),
    )

    with TestClient(create_app()) as client:
        response = client.get("/healthz")

    payload = response.json()
    assert response.status_code == 503
    assert payload["status"] == "error"
    assert payload["dependencies"] == {
        "mysql": "error",
        "redis": "ok",
        "s3": "ok",
    }
    assert payload["errors"] == {"mysql": "RuntimeError"}
    assert "must-not-leak" not in response.text
    assert "host=mysql" not in response.text
