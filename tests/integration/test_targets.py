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
from eval_auth.security import hash_password
from eval_auth.tokens import create_access_token
from eval_platform.config import get_settings
from support import query, require_test_database

pytestmark = pytest.mark.integration

DEFAULT_WORKSPACE = "8945dcbdf7a957b9a91b78344286ea93"
PASSWORD = "Correct-Horse-Battery-42!"
PASSWORD_HASH = hash_password(PASSWORD)
TABLES = (
    "eval_target_credential",
    "eval_target",
    "eval_audit_log",
    "platform_refresh_token",
    "platform_user",
    "workspace",
)


def _delete_rows() -> None:
    for table in TABLES:
        query(f"DELETE FROM {table}")


@pytest.fixture(autouse=True)
def target_database(ensure_schema):
    require_test_database()
    _delete_rows()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    query(
        "INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
        "VALUES (%s, 'Default Workspace', 'default', 1, %s, %s)",
        (DEFAULT_WORKSPACE, now, now),
    )
    yield
    _delete_rows()


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


class TargetHandler(BaseHTTPRequestHandler):
    token = "secret-token"

    def log_message(self, format, *args):
        return

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        return self.headers.get("Authorization") == f"Bearer {self.token}"

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/v1/system/version":
            return self._send(200, {"code": 0, "data": "3f2dfa7"})
        if path == "/api/v1/eval-target/version":
            return self._send(404, {"code": 404})
        if not self._authorized():
            return self._send(401, {"code": 401})
        if path == "/api/v1/chats":
            data = {"chats": [{"id": "chat_1", "name": "assistant",
                               "dataset_ids": ["kb_1"], "kb_ids": ["kb_1"]}], "total": 1}
            return self._send(200, {"code": 0, "data": data})
        if path == "/api/v1/chats/chat_1":
            return self._send(200, {"code": 0, "data": {
                "id": "chat_1", "name": "assistant", "dataset_ids": ["kb_1"],
                "llm_id": "llm_1", "prompt_config": {"system": "ping"},
            }})
        if path == "/api/v1/datasets":
            data = [{"id": "kb_1", "name": "manual", "language": "Chinese",
                     "embedding_model": "bge-m3"}]
            return self._send(200, {"code": 0, "data": data})
        if path == "/api/v1/datasets/kb_1":
            return self._send(200, {"code": 0, "data": {
                "id": "kb_1", "name": "manual", "language": "Chinese",
                "embedding_model": "bge-m3", "document_count": 30,
            }})
        return self._send(404, {"code": 404})

    def do_POST(self) -> None:
        if self.path != "/api/v1/chat/completions":
            return self._send(404, {"code": 404})
        if not self._authorized():
            return self._send(401, {"code": 401})
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        if body.get("store_history") is not False:
            return self._send(400, {"code": 400, "message": "history must be false"})
        data = {
            "answer": "根据手册，排查需要检查天线。",
            "reference": {"chunks": [{
                "id": "chunk_1", "content": "检查天线与馈线接头。",
                "document_id": "doc_1", "document_name": "手册.pdf",
                "dataset_id": "kb_1", "similarity": 0.91,
            }]},
            "knowledge": "[Document: 手册.pdf]\n检查天线与馈线接头。",
            "retrieval_rankings": {
                "initial": {"items": [{"rank": 1, "chunk_id": "chunk_1"}]},
                "final": {"items": [{"rank": 1, "chunk_id": "chunk_1", "score": 0.91}]},
            },
        }
        return self._send(200, {"code": 0, "data": data})


@pytest.fixture
def target_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def make_user(email: str, role: Role = Role.ADMIN,
              workspace_id: str = DEFAULT_WORKSPACE) -> str:
    user_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    query(
        """
        INSERT INTO platform_user
            (id, workspace_id, email, display_name, password_hash, role,
             status, last_login_at, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, 1, NULL, %s, %s)
        """,
        (user_id, workspace_id, email, email.split("@")[0], PASSWORD_HASH,
         role.value, now, now),
    )
    return user_id


def make_workspace(slug: str) -> str:
    workspace_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    query(
        "INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
        "VALUES (%s, %s, %s, 1, %s, %s)",
        (workspace_id, slug.title(), slug, now, now),
    )
    return workspace_id


def headers(user_id: str, workspace_id: str, role: Role) -> dict[str, str]:
    token = create_access_token(get_settings(), user_id, workspace_id, role)
    return {"Authorization": f"Bearer {token}"}


def create_target(client: TestClient, auth: dict[str, str], base_url: str,
                  name: str = "legacy") -> dict:
    response = client.post(
        "/api/v1/targets",
        headers=auth,
        json={
            "name": name,
            "description": "legacy target",
            "base_url": base_url,
            "auth_type": "legacy_api_token",
            "token": "secret-token",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_target_crud_encrypts_credential_and_isolates_workspace(
    client: TestClient, target_server: str
) -> None:
    admin = make_user("admin@example.com")
    other_ws = make_workspace("other")
    other = make_user("other@example.com", Role.ADMIN, other_ws)
    auth = headers(admin, DEFAULT_WORKSPACE, Role.ADMIN)
    target = create_target(client, auth, target_server)

    assert target["credential_fingerprint"]
    assert "token" not in target and "ciphertext" not in target
    row = query(
        "SELECT ciphertext, fingerprint FROM eval_target_credential WHERE target_id = %s",
        (target["target_id"],),
    )[0]
    assert row[0].startswith("v1:")
    assert "secret-token" not in row[0]
    assert row[1] == target["credential_fingerprint"]

    listed = client.get("/api/v1/targets", headers=auth).json()
    assert listed["total"] == 1
    assert client.get(
        f"/api/v1/targets/{target['target_id']}", headers=headers(other, other_ws, Role.ADMIN)
    ).status_code == 404
    assert client.get("/api/v1/targets", headers=headers(other, other_ws, Role.ADMIN)).json()["total"] == 0

    viewer = make_user("viewer@example.com", Role.VIEWER)
    viewer_auth = headers(viewer, DEFAULT_WORKSPACE, Role.VIEWER)
    denied = client.post(
        "/api/v1/targets", headers=viewer_auth,
        json={"name": "x", "base_url": target_server, "token": "secret-token"},
    )
    assert denied.status_code == 403

    updated = client.patch(
        f"/api/v1/targets/{target['target_id']}", headers=auth,
        json={"name": "renamed", "enabled": False},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "renamed"
    assert updated.json()["enabled"] is False

    rotated = client.post(
        f"/api/v1/targets/{target['target_id']}/credentials:rotate",
        headers=auth, json={"token": "rotated-token"},
    )
    assert rotated.status_code == 200
    assert rotated.json()["credential_fingerprint"] != target["credential_fingerprint"]
    assert len(query(
        "SELECT id FROM eval_target_credential WHERE target_id = %s", (target["target_id"],)
    )) == 1

    assert client.delete(
        f"/api/v1/targets/{target['target_id']}", headers=auth
    ).status_code == 204
    assert client.get(
        f"/api/v1/targets/{target['target_id']}", headers=auth
    ).status_code == 404
    assert query("SELECT id FROM eval_target_credential") == []


def test_probe_catalogs_and_debug_execute(client: TestClient, target_server: str) -> None:
    admin = make_user("admin@example.com")
    auth = headers(admin, DEFAULT_WORKSPACE, Role.ADMIN)
    target = create_target(client, auth, target_server)

    tested = client.post(f"/api/v1/targets/{target['target_id']}/test", headers=auth)
    assert tested.status_code == 200, tested.text
    assert tested.json()["health_status"] == "ok"
    assert tested.json()["adapter_name"] == "legacy_go_chat"
    assert client.get(f"/api/v1/targets/{target['target_id']}", headers=auth).json()[
        "health_status"
    ] == "unknown"

    probed = client.post(f"/api/v1/targets/{target['target_id']}/probe", headers=auth)
    assert probed.status_code == 200, probed.text
    detail = client.get(f"/api/v1/targets/{target['target_id']}", headers=auth).json()
    assert detail["health_status"] == "ok"
    assert detail["capabilities"]["execute"]["supported"] is True
    assert detail["contract_version"] == "legacy"

    chats = client.get(f"/api/v1/targets/{target['target_id']}/chats", headers=auth)
    assert chats.status_code == 200
    assert chats.json()["items"][0]["chat_id"] == "chat_1"
    chat = client.get(f"/api/v1/targets/{target['target_id']}/chats/chat_1", headers=auth)
    assert chat.json()["llm_id"] == "llm_1"
    kbs = client.get(f"/api/v1/targets/{target['target_id']}/kbs", headers=auth)
    assert kbs.json()["items"][0]["kb_id"] == "kb_1"
    kb = client.get(f"/api/v1/targets/{target['target_id']}/kbs/kb_1", headers=auth)
    assert kb.json()["document_count"] == 30
    unsupported = client.get(
        f"/api/v1/targets/{target['target_id']}/chunks/chunk_1?kb_id=kb_1", headers=auth
    )
    assert unsupported.status_code == 422

    executed = client.post(
        f"/api/v1/targets/{target['target_id']}/execute", headers=auth,
        json={
            "request_id": "eval_test_0001",
            "chat_id": "chat_1",
            "question": "哪些告警的排查需要检查天线？",
        },
    )
    assert executed.status_code == 200, executed.text
    result = executed.json()
    assert result["request_id"] == "eval_test_0001"
    assert result["answer"].startswith("根据手册")
    assert result["reference_chunks"][0]["chunk_id"] == "chunk_1"
    assert result["knowledge"].startswith("[Document:")
    assert result["retrieval_rankings"]["k"] == 1
    assert result["context_scope"] == "prompt"
    assert result["latency_ms"] >= 0
    assert result["token_usage"] is None
    audit = query(
        "SELECT detail FROM eval_audit_log WHERE action = 'target.execute'"
    )
    assert len(audit) == 1
    assert "哪些告警" not in audit[0][0]
    assert "根据手册" not in audit[0][0]


def test_probe_auth_failure_is_recorded(client: TestClient, target_server: str) -> None:
    admin = make_user("admin@example.com")
    auth = headers(admin, DEFAULT_WORKSPACE, Role.ADMIN)
    response = client.post(
        "/api/v1/targets", headers=auth,
        json={"name": "bad", "base_url": target_server, "auth_type": "legacy_api_token",
              "token": "wrong-token"},
    )
    target_id = response.json()["target_id"]
    tested = client.post(f"/api/v1/targets/{target_id}/test", headers=auth)
    assert tested.status_code == 424
    assert tested.json()["detail"]["code"] == "target_auth_failed"
    probed = client.post(f"/api/v1/targets/{target_id}/probe", headers=auth)
    assert probed.status_code == 424
    detail = client.get(f"/api/v1/targets/{target_id}", headers=auth).json()
    assert detail["health_status"] == "unreachable"
    assert detail["last_probe_error"]
