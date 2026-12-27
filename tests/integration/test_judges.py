from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from eval_api.main import create_app
from eval_auth.permissions import Role
from eval_auth.tokens import create_access_token
from eval_platform.config import get_settings
from eval_target.crypto import decrypt_credential
from support import query, require_test_database

pytestmark = pytest.mark.integration

WORKSPACE = "8945dcbdf7a957b9a91b78344286ea93"
ADMIN = "a" * 32


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@pytest.fixture(autouse=True)
def judge_db(ensure_schema):
    require_test_database()
    for table in ("eval_judge_model", "eval_audit_log", "platform_user", "workspace"):
        query(f"DELETE FROM {table}")
    now = _now()
    query(
        "INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
        "VALUES (%s, 'Default', 'default', 1, %s, %s)",
        (WORKSPACE, now, now),
    )
    query(
        "INSERT INTO platform_user (id, workspace_id, email, display_name, "
        "password_hash, role, status, created_at, updated_at) "
        "VALUES (%s, %s, 'admin@example.com', 'admin', 'x', 'admin', 1, %s, %s)",
        (ADMIN, WORKSPACE, now, now),
    )
    yield
    for table in ("eval_judge_model", "eval_audit_log", "platform_user", "workspace"):
        query(f"DELETE FROM {table}")


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def _auth() -> dict[str, str]:
    token = create_access_token(get_settings(), ADMIN, WORKSPACE, Role.ADMIN)
    return {"Authorization": f"Bearer {token}"}


def _create(client: TestClient, name: str = "judge-a", **overrides):
    payload = {
        "name": name,
        "provider": "openai-compatible",
        "base_url": "http://127.0.0.1:9/v1",
        "model_name": "qwen-test",
        "params": {"temperature": 0, "timeout": 5},
        "enabled": True,
    }
    payload.update(overrides)
    return client.post("/api/v1/judges", json=payload, headers=_auth())


class _JudgeHandler(BaseHTTPRequestHandler):
    last_payload: dict = {}

    def log_message(self, *args) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        _JudgeHandler.last_payload = json.loads(self.rfile.read(length))
        body = json.dumps({
            "model": "qwen-test",
            "choices": [{"message": {"content": "OK"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_create_list_encrypts_api_key_and_audits(client):
    response = _create(client, api_key="sk-secret-value")
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["has_api_key"] is True
    assert "sk-secret-value" not in response.text
    assert created["params"]["timeout"] == 5

    listing = client.get("/api/v1/judges", params={"query": "judge-a"}, headers=_auth())
    assert listing.status_code == 200, listing.text
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["judge_model_id"] == created["judge_model_id"]

    ciphertext = query(
        "SELECT api_key_ciphertext FROM eval_judge_model WHERE id = %s",
        (created["judge_model_id"],),
    )[0][0]
    assert ciphertext.startswith("v1:")
    assert decrypt_credential(get_settings(), ciphertext) == "sk-secret-value"

    actions = query(
        "SELECT action FROM eval_audit_log WHERE resource_id = %s ORDER BY created_at",
        (created["judge_model_id"],),
    )
    assert [row[0] for row in actions] == ["judge_model.create"]


def test_update_conflict_clear_key_and_delete(client):
    first = _create(client, name="judge-a", api_key="sk-a").json()
    second = _create(client, name="judge-b").json()

    conflict = client.patch(
        f"/api/v1/judges/{first['judge_model_id']}",
        json={"name": "judge-b"},
        headers=_auth(),
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "judge_model_name_exists"

    updated = client.patch(
        f"/api/v1/judges/{first['judge_model_id']}",
        json={"name": "judge-a2", "params": {"temperature": 0.2, "timeout": 8}},
        headers=_auth(),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "judge-a2"
    assert updated.json()["params"]["timeout"] == 8

    cleared = client.patch(
        f"/api/v1/judges/{first['judge_model_id']}",
        json={"clear_api_key": True},
        headers=_auth(),
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["has_api_key"] is False
    assert query(
        "SELECT api_key_ciphertext FROM eval_judge_model WHERE id = %s",
        (first["judge_model_id"],),
    )[0][0] is None

    assert client.delete(
        f"/api/v1/judges/{first['judge_model_id']}", headers=_auth()
    ).status_code == 204
    assert client.delete(
        f"/api/v1/judges/{second['judge_model_id']}", headers=_auth()
    ).status_code == 204
    assert client.delete(
        f"/api/v1/judges/{uuid.uuid4().hex}", headers=_auth()
    ).status_code == 404


def test_connection_test_uses_configured_limits(client):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _JudgeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        created = _create(
            client,
            base_url=f"http://127.0.0.1:{server.server_port}/v1",
            params={"temperature": 0, "max_tokens": 32, "timeout": 5},
        ).json()
        response = client.post(
            f"/api/v1/judges/{created['judge_model_id']}/test", headers=_auth()
        )
        assert response.status_code == 200, response.text
        assert response.json()["content"] == "OK"
        assert _JudgeHandler.last_payload["max_tokens"] == 32
        actions = query(
            "SELECT action FROM eval_audit_log WHERE resource_id = %s ORDER BY created_at",
            (created["judge_model_id"],),
        )
        assert [row[0] for row in actions] == ["judge_model.create", "judge_model.test"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_disabled_model_cannot_be_tested(client):
    created = _create(client, enabled=False).json()
    response = client.post(
        f"/api/v1/judges/{created['judge_model_id']}/test", headers=_auth()
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_judge_model"
