"""Local workbench and regular API must keep separate access boundaries."""

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import ValidationError

from eval_api.main import create_app
from eval_auth.dependencies import require_permission
from eval_auth.permissions import Permission, Role
from eval_auth.service import AuthService
from eval_platform.config import Settings

KEY = "a" * 64
HEADERS = {"X-Eval-Workbench-Key": KEY}
WORKSPACE = "b" * 32


def local_app(monkeypatch, workspace=WORKSPACE):
    monkeypatch.setattr(AuthService, "workbench_workspace", lambda self: workspace)
    app = create_app(Settings(env="development", workbench_key=KEY))

    @app.post("/check")
    def check(actor=Depends(require_permission(Permission.CREATE))):
        return {"role": actor.role, "workspace": actor.workspace_id, "id": actor.user_id}

    @app.get("/check-admin")
    def check_admin(actor=Depends(require_permission(Permission.MANAGE_USERS))):
        return actor.role

    return app


def test_workbench_has_no_account_routes_and_requires_key(monkeypatch):
    with TestClient(local_app(monkeypatch)) as client:
        assert client.post("/api/v1/auth/login").status_code == 404
        assert client.get("/api/v1/users", headers=HEADERS).status_code == 404
        assert client.get("/api/v1/metrics").status_code == 401
        assert client.get("/api/v1/metrics", headers={"X-Eval-Workbench-Key": "wrong"}).status_code == 401
        assert client.get("/api/v1/metrics", headers=HEADERS).status_code == 200
        assert client.get("/api/v1/internal/runs/" + "0" * 32 + "/plan", headers=HEADERS).status_code == 401


def test_workbench_editor_cannot_manage_users(monkeypatch):
    with TestClient(local_app(monkeypatch)) as client:
        assert client.get("/check-admin", headers=HEADERS).status_code == 403
        assert client.post("/check", headers=HEADERS).status_code == 403
        headers = {**HEADERS, "X-Requested-With": "XMLHttpRequest"}
        actor = client.post("/check", headers=headers).json()
        assert actor["role"] == Role.EDITOR
        assert actor["workspace"] == WORKSPACE
        assert len(actor["id"]) == 32
        assert client.post("/check", headers=headers).json() == actor


def test_workbench_rejects_missing_or_inactive_workspace(monkeypatch):
    with TestClient(local_app(monkeypatch, None)) as client:
        assert client.get("/api/v1/metrics", headers=HEADERS).status_code == 403


@pytest.mark.parametrize("env,key", [("production", KEY), ("development", "")])
def test_regular_api_requires_original_auth(env, key):
    with TestClient(create_app(Settings(env=env, workbench_key=key))) as client:
        assert client.get("/api/v1/metrics", headers=HEADERS).status_code == 401
        assert client.get("/api/v1/users", headers=HEADERS).status_code == 401


def test_short_workbench_key_fails_closed():
    with pytest.raises(ValidationError):
        Settings(workbench_key="too-short")
