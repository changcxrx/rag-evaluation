from __future__ import annotations

import hashlib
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
from support import query, require_test_database

pytestmark = pytest.mark.integration

WORKSPACE = "8945dcbdf7a957b9a91b78344286ea93"
OTHER_WORKSPACE = "1" * 32
ADMIN = "a" * 32
WORKER_TOKEN = "p3.2-worker-test-token"
TABLES = (
    "eval_metric_result", "eval_case_result", "eval_run_batch", "eval_run",
    "eval_judge_model", "eval_worker_credential", "eval_audit_log",
    "platform_user", "workspace",
)


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _delete_rows() -> None:
    for table in TABLES:
        query(f"DELETE FROM {table}")


@pytest.fixture(autouse=True)
def scoring_db(ensure_schema):
    require_test_database()
    _delete_rows()
    now = _now()
    query("INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
          "VALUES (%s, 'Default', 'default', 1, %s, %s)", (WORKSPACE, now, now))
    query("INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
          "VALUES (%s, 'Other', 'other', 1, %s, %s)", (OTHER_WORKSPACE, now, now))
    query("INSERT INTO platform_user (id, workspace_id, email, display_name, "
          "password_hash, role, status, created_at, updated_at) "
          "VALUES (%s, %s, 'admin@example.com', 'admin', 'x', 'admin', 1, %s, %s)",
          (ADMIN, WORKSPACE, now, now))
    query("INSERT INTO eval_worker_credential (id, workspace_id, name, token_hash, "
          "enabled, created_by, created_at) VALUES (%s, %s, 'test', %s, 1, %s, %s)",
          (uuid.uuid4().hex, WORKSPACE, hashlib.sha256(WORKER_TOKEN.encode()).hexdigest(),
           ADMIN, now))
    yield
    _delete_rows()


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def _auth(workspace: str = WORKSPACE) -> dict[str, str]:
    token = create_access_token(get_settings(), ADMIN, workspace, Role.ADMIN)
    return {"Authorization": f"Bearer {token}"}


def _worker() -> dict[str, str]:
    return {"X-Eval-Worker-Token": WORKER_TOKEN}


def _make_run(metrics=("hit_rate_at_k", "faithfulness")) -> tuple[str, list[str]]:
    run_id = uuid.uuid4().hex
    now = _now()
    case_ids = []
    query(
        "INSERT INTO eval_run (id, workspace_id, target_id, dataset_id, version_id, "
        "chat_id, adapter_name, metric_names, metric_rule_versions, status, case_count, "
        "total_cases, successful_cases, failed_cases, finished_cases, progress, "
        "created_by, created_at, updated_at, extra) "
        "VALUES (%s, %s, %s, %s, %s, 'chat_1', 'legacy', %s, %s, 'completed', 2, 2, "
        "2, 0, 2, 1.0, %s, %s, %s, '{}')",
        (run_id, WORKSPACE, "t" * 32, "d" * 32, "v" * 32,
         json.dumps(list(metrics)), json.dumps({
             name: "retrieval-v1" if name in {
                 "hit_rate_at_k", "recall_at_k", "precision_at_k", "mrr", "ndcg_at_k"
             } else "deepeval-4.3.4" for name in metrics}),
         ADMIN, now, now),
    )
    query("INSERT INTO eval_run_batch (id, run_id, workspace_id, batch_no, case_ids, "
          "status, created_at, updated_at) VALUES (%s, %s, %s, 0, %s, 'completed', %s, %s)",
          (uuid.uuid4().hex, run_id, WORKSPACE, json.dumps(["q-1", "q-2"]), now, now))
    for index, case_id in enumerate(("q-1", "q-2")):
        result_id = uuid.uuid4().hex
        case_ids.append(case_id)
        query(
            "INSERT INTO eval_case_result (id, run_id, workspace_id, target_id, case_id, "
            "question, expected_output, actual_output, golden_context, retrieval_context, "
            "evidence_knowledge, evidence_chunks, execution_status, case_status, batch_no, "
            "extra, created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, 'answer', "
            "'real answer', %s, %s, 'knowledge', %s, 'completed', 'completed', 0, %s, %s, %s)",
            (result_id, run_id, WORKSPACE, "t" * 32, case_id, f"question {index}",
             json.dumps(["golden"]), json.dumps(["retrieved"]),
             json.dumps([{"chunk_id": "chunk-1"}]),
             json.dumps({"additional_metadata": {}, "retrieval_rankings": {
                 "final": {"executed": True, "available": True,
                           "items": [{"chunk_id": "chunk-1"}]}}}), now, now),
        )
    return run_id, case_ids


def _metric(name: str, score: float, status: str = "completed") -> dict:
    return {"metric_name": name, "status": status, "score": score, "threshold": 0.5,
            "passed": score >= 0.5, "reason": "real reason",
            "rule_version": "retrieval-v1" if name in {
                "hit_rate_at_k", "recall_at_k", "precision_at_k", "mrr", "ndcg_at_k"
            } else "deepeval-4.3.4",
            "extra": {"token_usage": {"total_tokens": 9}}}


def test_plan_results_aggregation_and_queries(client: TestClient) -> None:
    run_id, case_ids = _make_run()
    plan = client.get(f"/api/v1/internal/runs/{run_id}/plan", headers=_worker())
    assert plan.status_code == 200, plan.text
    body = plan.json()
    assert body["metric_names"] == ["hit_rate_at_k", "faithfulness"]
    first = next(case for case in body["cases"] if case["case_id"] == case_ids[0])
    assert first["golden"]["input"] == "question 0"
    assert first["execution"]["actual_output"] == "real answer"

    payload = {"worker_id": "w1", "cases": [
        {"case_id": case_ids[0], "metrics": [_metric("hit_rate_at_k", 1.0),
                                             _metric("faithfulness", 0.8)]},
        {"case_id": case_ids[1], "metrics": [_metric("hit_rate_at_k", 0.0),
                                             _metric("faithfulness", 0.6)]},
    ]}
    written = client.post(f"/api/v1/internal/runs/{run_id}/results",
                          headers=_worker(), json=payload)
    assert written.status_code == 200, written.text
    assert written.json()["written"] == 4
    state = client.post(f"/api/v1/internal/runs/{run_id}/complete",
                        headers=_worker(), json={"worker_id": "w1"})
    assert state.status_code == 200, state.text
    assert state.json()["scoring_status"] == "completed"

    status = client.get(f"/api/v1/runs/{run_id}/scoring", headers=_auth()).json()
    assert status["result_count"] == 4
    assert status["completed"] == 4
    assert status["scoring_status"] == "completed"

    summary = client.get(f"/api/v1/runs/{run_id}/metrics/summary",
                         headers=_auth()).json()
    assert summary["scored_results"] == 4
    assert summary["overall_avg_score"] == pytest.approx(0.6)
    hit = next(item for item in summary["items"] if item["metric_name"] == "hit_rate_at_k")
    assert hit["avg_score"] == 0.5
    assert hit["pass_rate"] == 0.5

    results = client.get(f"/api/v1/runs/{run_id}/metrics", headers=_auth()).json()
    assert results["total"] == 4
    assert results["items"][0]["case_id"] in case_ids
    assert results["items"][0]["token_usage"] == {"total_tokens": 9}

    by_case = client.get(f"/api/v1/runs/{run_id}/cases/{case_ids[0]}/metrics",
                         headers=_auth()).json()
    assert by_case["question"] == "question 0"
    assert len(by_case["items"]) == 2

    by_metric = client.get(f"/api/v1/runs/{run_id}/metrics/faithfulness/cases",
                           headers=_auth()).json()
    assert by_metric["total"] == 2
    assert {item["question"] for item in by_metric["items"]} == {
        "question 0", "question 1"}


def test_results_are_idempotent_and_partial_status(client: TestClient) -> None:
    run_id, case_ids = _make_run()
    first = {"cases": [{"case_id": case_ids[0], "metrics": [
        _metric("hit_rate_at_k", 1.0), _metric("faithfulness", 0.0, "scoring_failed")]}]}
    assert client.post(f"/api/v1/internal/runs/{run_id}/results",
                       headers=_worker(), json=first).status_code == 200
    assert client.post(f"/api/v1/internal/runs/{run_id}/results",
                       headers=_worker(),
                       json=first).json()["written"] == 0
    state = client.post(f"/api/v1/internal/runs/{run_id}/complete",
                        headers=_worker(), json={}).json()
    assert state["scoring_status"] == "running"
    second = {"cases": [{"case_id": case_ids[1], "metrics": [
        _metric("hit_rate_at_k", 0.0), _metric("faithfulness", 0.0, "scoring_failed")]}]}
    client.post(f"/api/v1/internal/runs/{run_id}/results", headers=_worker(), json=second)
    state = client.post(f"/api/v1/internal/runs/{run_id}/complete",
                        headers=_worker(), json={}).json()
    assert state["scoring_status"] == "partial"
    assert state["scoring_failed"] == 2


def test_workspace_and_metric_validation(client: TestClient) -> None:
    run_id, case_ids = _make_run()
    query("INSERT INTO platform_user (id, workspace_id, email, display_name, "
          "password_hash, role, status, created_at, updated_at) "
          "VALUES (%s, %s, 'other@example.com', 'other', 'x', 'admin', 1, %s, %s)",
          ("b" * 32, OTHER_WORKSPACE, _now(), _now()))
    other = create_access_token(get_settings(), "b" * 32, OTHER_WORKSPACE, Role.ADMIN)
    assert client.get(f"/api/v1/runs/{run_id}/scoring",
                      headers={"Authorization": f"Bearer {other}"}).status_code == 404
    bad = {"cases": [{"case_id": case_ids[0], "metrics": [_metric("bogus", 0.5)]}]}
    response = client.post(f"/api/v1/internal/runs/{run_id}/results",
                           headers=_worker(), json=bad)
    assert response.status_code == 422, response.text
    assert "not part of this run" in response.json()["detail"]["message"]


class _JudgeHandler(BaseHTTPRequestHandler):
    calls = 0

    def log_message(self, format, *args):
        return

    def do_POST(self):
        _JudgeHandler.calls += 1
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        assert body["messages"][1]["content"] == "score this"
        payload = {"choices": [{"message": {"content": '{"score": 1, "reason": "ok"}'}}],
                   "usage": {"prompt_tokens": 3, "completion_tokens": 4,
                             "total_tokens": 7}}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_judge_proxy_returns_content_and_usage(client: TestClient) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _JudgeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        judge_id = uuid.uuid4().hex
        query("INSERT INTO eval_judge_model (id, workspace_id, name, provider, base_url, "
              "model_name, enabled, created_at, updated_at) VALUES (%s, %s, 'judge', "
              "'openai-compatible', %s, 'qwen-test', 1, %s, %s)",
              (judge_id, WORKSPACE, f"http://127.0.0.1:{server.server_port}",
               _now(), _now()))
        response = client.post("/api/v1/internal/judge", headers=_worker(), json={
            "judge_model_id": judge_id, "prompt": "score this", "temperature": 0})
        assert response.status_code == 200, response.text
        assert response.json()["content"] == '{"score": 1, "reason": "ok"}'
        assert response.json()["usage"]["total_tokens"] == 7
        assert _JudgeHandler.calls == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
