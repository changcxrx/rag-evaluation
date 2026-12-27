from __future__ import annotations

import json
import threading
import time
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
    "eval_metric_result",
    "eval_case_result",
    "eval_run_batch",
    "eval_target_snapshot",
    "eval_run",
    "eval_target_credential",
    "eval_target",
    "eval_dataset_sample",
    "eval_dataset_version",
    "eval_dataset",
    "eval_audit_log",
    "platform_refresh_token",
    "platform_user",
    "workspace",
)


def _delete_rows() -> None:
    for table in TABLES:
        query(f"DELETE FROM {table}")


@pytest.fixture(autouse=True)
def run_database(ensure_schema):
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
    calls = 0
    fail_questions: set[str] = set()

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
                "llm_id": "llm_1", "prompt_config": {
                    "system": "Answer with evidence.",
                    "parameters": {"temperature": 0.1},
                },
                "top_k": 10, "top_n": 5, "similarity_threshold": 0.2,
                "vector_similarity_weight": 0.3,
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
        TargetHandler.calls += 1
        if body.get("question") in TargetHandler.fail_questions:
            return self._send(500, {"code": 500, "message": "upstream failure"})
        data = {
            "answer": f"答案 {body.get('question')}",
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
    TargetHandler.calls = 0
    TargetHandler.fail_questions = set()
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


def make_dataset(user_id: str, count: int = 5) -> tuple[str, str]:
    dataset_id = uuid.uuid4().hex
    version_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    dataset_hash = "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex
    query(
        "INSERT INTO eval_dataset (id, workspace_id, name, latest_version_no, "
        "version_count, sample_count, status, created_by, created_at, updated_at) "
        "VALUES (%s, %s, 'test-dataset', 1, 1, %s, 1, %s, %s, %s)",
        (dataset_id, DEFAULT_WORKSPACE, count, user_id, now, now),
    )
    query(
        "INSERT INTO eval_dataset_version (id, dataset_id, workspace_id, version_no, "
        "file_name, file_format, file_hash, file_size, storage_bucket, storage_key, "
        "dataset_hash, total_rows, valid_rows, invalid_rows, warning_count, "
        "import_status, created_by, created_at) "
        "VALUES (%s, %s, %s, 1, 'goldens.jsonl', 'jsonl', %s, 10, 'test', "
        "'test/goldens.jsonl', %s, %s, %s, 0, 0, 'success', %s, %s)",
        (version_id, dataset_id, DEFAULT_WORKSPACE, uuid.uuid4().hex,
         dataset_hash, count, count, user_id, now),
    )
    for index in range(count):
        query(
            "INSERT INTO eval_dataset_sample (id, dataset_id, version_id, workspace_id, "
            "seq, sample_id, input, expected_output, context, content_hash) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (uuid.uuid4().hex, dataset_id, version_id, DEFAULT_WORKSPACE, index,
             f"q-{index + 1}", f"问题 {index + 1}？", "存在",
             json.dumps(["golden context"]), uuid.uuid4().hex),
        )
    return dataset_id, version_id


def create_target(client: TestClient, auth: dict[str, str], base_url: str) -> str:
    response = client.post(
        "/api/v1/targets", headers=auth,
        json={"name": "legacy", "base_url": base_url,
              "auth_type": "legacy_api_token", "token": "secret-token"},
    )
    assert response.status_code == 201, response.text
    target_id = response.json()["target_id"]
    probed = client.post(f"/api/v1/targets/{target_id}/probe", headers=auth)
    assert probed.status_code == 200, probed.text
    return target_id


def create_run(client: TestClient, auth: dict[str, str], target_id: str,
               dataset_id: str, version_id: str, dispatch: bool = True) -> dict:
    response = client.post(
        "/api/v1/runs", headers=auth,
        json={
            "target_id": target_id, "chat_id": "chat_1",
            "dataset_id": dataset_id, "version_id": version_id,
            "metric_names": ["hit_rate_at_k", "faithfulness"],
            "batch_size": 2, "dispatch": dispatch,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def wait_for_run(client: TestClient, auth: dict[str, str], run_id: str) -> dict:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/runs/{run_id}", headers=auth)
        assert response.status_code == 200, response.text
        payload = response.json()
        if payload["status"] in {"completed", "partial", "failed", "canceled"}:
            return payload
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} did not finish")


def test_create_dispatch_query_and_snapshot(client: TestClient,
                                            target_server: str) -> None:
    admin = make_user("admin@example.com")
    auth = headers(admin, DEFAULT_WORKSPACE, Role.ADMIN)
    dataset_id, version_id = make_dataset(admin)
    target_id = create_target(client, auth, target_server)

    created = create_run(client, auth, target_id, dataset_id, version_id)
    run_id = created["run_id"]
    assert created["status"] in {"queued", "running", "completed"}
    assert created["total_cases"] == 5
    assert created["snapshot"]["snapshot_status"] == "partial"
    assert "kbs.index_version" in created["snapshot"]["unavailable_fields"]
    assert created["snapshot"]["prompt_hash"].startswith("sha256:")
    assert created["snapshot"]["model"]["llm_id"] == "llm_1"
    assert created["snapshot"]["retrieval"]["top_k"] == 10
    assert created["snapshot"]["metric_rule_versions"]["hit_rate_at_k"] == "retrieval-v1"

    finished = wait_for_run(client, auth, run_id)
    assert finished["status"] == "completed"
    assert finished["successful_cases"] == 5
    assert finished["failed_cases"] == 0
    assert finished["progress"] == 1.0
    assert TargetHandler.calls == 5

    progress = client.get(f"/api/v1/runs/{run_id}/progress", headers=auth).json()
    assert progress["completed_cases"] == 5
    assert progress["pending_cases"] == 0
    assert progress["duration_ms"] >= 0

    batches = client.get(f"/api/v1/runs/{run_id}/batches", headers=auth).json()
    assert batches["total"] == 3
    assert [item["status"] for item in batches["items"]] == ["completed"] * 3

    cases = client.get(f"/api/v1/runs/{run_id}/cases", headers=auth).json()
    assert cases["total"] == 5
    assert cases["items"][0]["actual_output"]
    assert cases["items"][0]["chunk_count"] == 1

    case_id = cases["items"][0]["case_id"]
    detail = client.get(f"/api/v1/runs/{run_id}/cases/{case_id}", headers=auth).json()
    assert detail["expected_output"] == "存在"
    assert detail["evidence_chunks"][0]["chunk_id"] == "chunk_1"
    assert detail["retrieval_rankings"]["k"] == 1

    evidence = client.get(
        f"/api/v1/runs/{run_id}/cases/{case_id}/execution", headers=auth
    ).json()
    assert evidence["execution_status"] == "completed"
    assert evidence["context_scope"] == "prompt"
    assert evidence["token_usage"] is None
    assert evidence["target_http_status"] == 200


def test_partial_failure_status(client: TestClient, target_server: str) -> None:
    admin = make_user("admin@example.com")
    auth = headers(admin, DEFAULT_WORKSPACE, Role.ADMIN)
    dataset_id, version_id = make_dataset(admin)
    target_id = create_target(client, auth, target_server)
    TargetHandler.fail_questions = {"问题 2？"}

    created = create_run(client, auth, target_id, dataset_id, version_id)
    run_id = created["run_id"]
    finished = wait_for_run(client, auth, run_id)
    assert finished["status"] == "partial"
    assert finished["successful_cases"] == 4
    assert finished["failed_cases"] == 1
    assert finished["finished_cases"] == 5

    cases = client.get(f"/api/v1/runs/{run_id}/cases", headers=auth).json()
    failed = [item for item in cases["items"] if item["case_status"] == "failed"]
    assert len(failed) == 1
    assert failed[0]["question"] == "问题 2？"
    assert failed[0]["execution_status"] == "failed"
    assert failed[0]["failure_kind"] == "error"
    assert failed[0]["target_http_status"] == 500

    batches = client.get(f"/api/v1/runs/{run_id}/batches", headers=auth).json()
    assert [item["status"] for item in batches["items"]] == [
        "partial", "completed", "completed"
    ]


def test_invalid_metric_and_missing_version(client: TestClient,
                                            target_server: str) -> None:
    admin = make_user("admin@example.com")
    auth = headers(admin, DEFAULT_WORKSPACE, Role.ADMIN)
    dataset_id, version_id = make_dataset(admin, count=1)
    target_id = create_target(client, auth, target_server)
    base = {
        "target_id": target_id, "chat_id": "chat_1",
        "dataset_id": dataset_id, "version_id": version_id,
    }
    response = client.post(
        "/api/v1/runs", headers=auth,
        json={**base, "metric_names": ["not_a_metric"]},
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["message"] == "unknown metric: not_a_metric"
    response = client.post(
        "/api/v1/runs", headers=auth,
        json={**base, "version_id": "0" * 32},
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "dataset_unavailable"


def test_workspace_isolation_viewer_and_cancel(client: TestClient,
                                               target_server: str) -> None:
    admin = make_user("admin@example.com")
    auth = headers(admin, DEFAULT_WORKSPACE, Role.ADMIN)
    dataset_id, version_id = make_dataset(admin, count=2)
    target_id = create_target(client, auth, target_server)
    created = create_run(client, auth, target_id, dataset_id, version_id, dispatch=False)
    run_id = created["run_id"]
    assert created["status"] == "pending"
    assert created["pending_cases"] == 2

    viewer = make_user("viewer@example.com", Role.VIEWER)
    viewer_auth = headers(viewer, DEFAULT_WORKSPACE, Role.VIEWER)
    assert client.post(
        "/api/v1/runs", headers=viewer_auth,
        json={"target_id": target_id, "chat_id": "chat_1",
              "dataset_id": dataset_id, "version_id": version_id},
    ).status_code == 403

    other_ws = make_workspace("other")
    other = make_user("other@example.com", Role.ADMIN, other_ws)
    other_auth = headers(other, other_ws, Role.ADMIN)
    assert client.get(f"/api/v1/runs/{run_id}", headers=other_auth).status_code == 404
    assert client.get(f"/api/v1/runs/{run_id}/cases", headers=other_auth).status_code == 404

    canceled = client.post(f"/api/v1/runs/{run_id}/cancel", headers=auth)
    assert canceled.status_code == 200, canceled.text
    assert canceled.json()["status"] == "canceled"
    assert canceled.json()["pending_cases"] == 0

    dispatched = client.post(f"/api/v1/runs/{run_id}/dispatch", headers=auth)
    assert dispatched.status_code == 409
