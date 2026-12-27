from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from eval_api.main import create_app
from eval_auth.permissions import Role
from eval_auth.security import hash_password
from eval_auth.tokens import create_access_token
from eval_core.metrics import METRIC_SPECS
from eval_platform.config import get_settings
from support import query

pytestmark = pytest.mark.integration

PASSWORD = "Report-Test-Password-42!"
PASSWORD_HASH = hash_password(PASSWORD)
NOW = datetime.now(timezone.utc).replace(tzinfo=None)
TABLES = (
    "eval_report", "eval_run_comparison", "eval_metric_result",
    "eval_case_result", "eval_run_batch", "eval_target_snapshot", "eval_run",
    "eval_dataset_sample", "eval_dataset_version", "eval_dataset",
    "eval_audit_log", "platform_api_key", "platform_user", "workspace",
)


def _delete_workspace(workspace_id: str) -> None:
    for table in TABLES:
        if table == "workspace":
            continue
        query(f"DELETE FROM {table} WHERE workspace_id = %s", (workspace_id,))
    query("DELETE FROM workspace WHERE id = %s", (workspace_id,))


def make_workspace() -> str:
    workspace_id = uuid.uuid4().hex
    query("INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
          "VALUES (%s, 'Report Workspace', %s, 1, %s, %s)",
          (workspace_id, f"report-{workspace_id[:8]}", NOW, NOW))
    return workspace_id


def make_user(workspace_id: str) -> str:
    user_id = uuid.uuid4().hex
    query("INSERT INTO platform_user (id, workspace_id, email, display_name, "
          "password_hash, role, status, created_at, updated_at) "
          "VALUES (%s, %s, %s, 'report-admin', %s, 'admin', 1, %s, %s)",
          (user_id, workspace_id, f"{user_id[:8]}@example.com", PASSWORD_HASH, NOW, NOW))
    return user_id


def make_dataset(workspace_id: str, user_id: str) -> tuple[str, str]:
    dataset_id, version_id = uuid.uuid4().hex, uuid.uuid4().hex
    dataset_hash = "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex
    query("INSERT INTO eval_dataset (id, workspace_id, name, latest_version_no, "
          "version_count, sample_count, status, created_by, created_at, updated_at) "
          "VALUES (%s, %s, %s, 1, 1, 3, 1, %s, %s, %s)",
          (dataset_id, workspace_id, f"report-dataset-{dataset_id[:8]}",
           user_id, NOW, NOW))
    query("INSERT INTO eval_dataset_version (id, dataset_id, workspace_id, version_no, "
          "file_name, file_format, file_hash, file_size, storage_bucket, storage_key, "
          "dataset_hash, total_rows, valid_rows, invalid_rows, warning_count, "
          "import_status, created_by, created_at) VALUES "
          "(%s, %s, %s, 1, 'goldens.jsonl', 'jsonl', %s, 10, 'test', 'test/key', "
          "%s, 3, 3, 0, 0, 'success', %s, %s)",
          (version_id, dataset_id, workspace_id, uuid.uuid4().hex, dataset_hash,
           user_id, NOW))
    return dataset_id, version_id


def make_run(workspace_id: str, user_id: str, dataset_id: str, version_id: str,
             status: str = "completed") -> dict:
    run_id = uuid.uuid4().hex
    cases = [
        ("q-1", 0.8, 0.0, "completed", 100),
        ("q-2", 0.6, 0.0, "completed", 200),
        ("q-3", None, 0.0, "not_applicable", 300),
    ]
    query("INSERT INTO eval_run (id, workspace_id, target_id, dataset_id, version_id, "
          "chat_id, adapter_name, contract_version, metric_names, metric_rule_versions, "
          "status, case_count, completed_count, not_applicable_count, batch_size, "
          "total_cases, finished_cases, successful_cases, failed_cases, pending_cases, "
          "progress, started_at, finished_at, created_by, created_at, updated_at, extra) "
          "VALUES (%s, %s, %s, %s, %s, 'chat-1', 'legacy_go_chat', 'v1', %s, %s, %s, "
          "3, 0, 0, 3, 3, 3, 3, 0, 0, 1.0, %s, %s, %s, %s, %s, %s)",
          (run_id, workspace_id, uuid.uuid4().hex, dataset_id, version_id,
           json.dumps(["faithfulness", "hit_rate_at_k", "evidence_groups"]),
           json.dumps({"faithfulness": "deepeval-4.3.4",
                       "hit_rate_at_k": "retrieval-v1",
                       "evidence_groups": "domain-v1"}),
           status, NOW - timedelta(seconds=2), NOW, user_id, NOW, NOW,
           json.dumps({"scoring_status": "completed", "name": "report test run"})))
    for index, (case_id, faith, hit, case_status, latency) in enumerate(cases):
        case_result_id = uuid.uuid4().hex
        extra = {"additional_metadata": {
            "gold_chunk_ids": ["gold-1"] if case_id != "q-3" else [],
            "evidence_groups": [{"required": [f"{case_id}-E1"]}],
        }}
        query("INSERT INTO eval_case_result (id, run_id, workspace_id, target_id, case_id, "
              "question, expected_output, actual_output, golden_context, retrieval_context, "
              "evidence_knowledge, evidence_chunks, execution_status, case_status, batch_no, "
              "latency_ms, extra, finished_at, created_at, updated_at) VALUES "
              "(%s, %s, %s, %s, %s, %s, 'gold answer', %s, '[\"gold context\"]', "
              "'[\"actual context\"]', 'prompt context', %s, 'completed', %s, 0, %s, %s, "
              "%s, %s, %s)",
              (case_result_id, run_id, workspace_id, uuid.uuid4().hex, case_id,
               f"question {case_id}", f"answer {case_id}",
               json.dumps([{"chunk_id": "actual-1", "document_id": "doc-1",
                            "content": "evidence"}]), case_status, latency,
               json.dumps(extra), NOW, NOW, NOW))
        for name, score, metric_status in (
            ("faithfulness", faith, "completed" if faith is not None else "not_applicable"),
            ("hit_rate_at_k", hit, "completed"),
            ("evidence_groups", None, "not_applicable"),
        ):
            spec = METRIC_SPECS[name]
            query("INSERT INTO eval_metric_result (id, run_id, case_result_id, workspace_id, "
                  "metric_name, metric_group, score, threshold, passed, reason, status, "
                  "rule_version, context_source, extra, created_at, updated_at) VALUES "
                  "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                  (uuid.uuid4().hex, run_id, case_result_id, workspace_id, name, spec.group,
                   score, spec.threshold, None if score is None else score >= spec.threshold,
                   f"reason {name} {case_id}", metric_status, spec.rule_version,
                   spec.context_source, json.dumps({"prompt_hash": "hash"}), NOW, NOW))
    return {"run_id": run_id, "cases": cases}


@pytest.fixture
def setup():
    workspace_id = make_workspace()
    user_id = make_user(workspace_id)
    dataset_id, version_id = make_dataset(workspace_id, user_id)
    token = create_access_token(get_settings(), user_id, workspace_id, Role.ADMIN)
    try:
        yield {"workspace_id": workspace_id, "user_id": user_id,
               "dataset_id": dataset_id, "version_id": version_id,
               "auth": {"Authorization": f"Bearer {token}"}}
    finally:
        _delete_workspace(workspace_id)


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def generate(client: TestClient, setup: dict, run_id: str) -> dict:
    response = client.post(f"/api/v1/runs/{run_id}/report", headers=setup["auth"])
    assert response.status_code == 201, response.text
    return response.json()


def test_run_report_metrics_na_distribution_and_cases(client: TestClient, setup: dict):
    run_id = make_run(setup["workspace_id"], setup["user_id"],
                      setup["dataset_id"], setup["version_id"])["run_id"]
    body = generate(client, setup, run_id)
    content = body["report_content"]
    faith = next(item for item in content["metrics"] if item["metric_name"] == "faithfulness")
    hit = next(item for item in content["metrics"] if item["metric_name"] == "hit_rate_at_k")
    evidence = next(item for item in content["metrics"]
                    if item["metric_name"] == "evidence_groups")
    assert faith["scored_count"] == 2 and faith["mean"] == 0.7
    assert faith["not_applicable_count"] == 1
    assert hit["mean"] == 0.0
    assert evidence["not_applicable_count"] == 3 and evidence["mean"] is None
    assert content["overall"]["overall_avg_score"] == round(1.4 / 5, 6)
    assert len(content["distributions"]["faithfulness"]["raw_scores"]) == 2
    assert body["case_count"] == 3
    assert body["returned_case_count"] == 3
    assert len(body["cases"]) == 3
    filtered = client.get(f"/api/v1/runs/{run_id}/report", headers=setup["auth"],
                          params={"metric_name": "faithfulness", "min_score": 0.7,
                                  "max_score": 0.9})
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["returned_case_count"] == 1
    assert filtered.json()["cases"][0]["case_id"] == "q-1"
    assert filtered.json()["case_count"] == 3
    case = body["cases"][0]
    assert case["gold_chunk_ids"] == ["gold-1"]
    assert case["actual_chunk_ids"] == ["actual-1"]
    assert case["evidence_unit_ids"] == ["q-1-E1"]
    assert case["metric_results"]
    assert content["data_quality"]["warnings"]


def test_scoring_failure_is_not_zero_and_missing_report(client: TestClient, setup: dict):
    run_id = make_run(setup["workspace_id"], setup["user_id"],
                      setup["dataset_id"], setup["version_id"])["run_id"]
    missing = client.get(f"/api/v1/runs/{run_id}/report", headers=setup["auth"])
    assert missing.status_code == 404
    query("UPDATE eval_metric_result SET status = 'scoring_failed', score = NULL, "
          "passed = NULL WHERE run_id = %s AND metric_name = 'faithfulness' "
          "AND score = 0.6", (run_id,))
    body = generate(client, setup, run_id)
    faith = next(item for item in body["report_content"]["metrics"]
                 if item["metric_name"] == "faithfulness")
    assert faith["scored_count"] == 1 and faith["mean"] == 0.8
    assert faith["scoring_failed_count"] == 1
    assert body["report_content"]["overall"]["overall_avg_score"] == 0.2


def test_report_is_workspace_scoped(client: TestClient, setup: dict):
    run_id = make_run(setup["workspace_id"], setup["user_id"],
                      setup["dataset_id"], setup["version_id"])["run_id"]
    report = generate(client, setup, run_id)
    other_workspace = make_workspace()
    other_user = make_user(other_workspace)
    other_auth = {"Authorization": "Bearer " + create_access_token(
        get_settings(), other_user, other_workspace, Role.ADMIN)}
    try:
        assert client.get(f"/api/v1/runs/{run_id}/report",
                          headers=other_auth).status_code == 404
        assert client.get(f"/api/v1/reports/{report['report_id']}",
                          headers=other_auth).status_code == 404
    finally:
        _delete_workspace(other_workspace)


def test_low_score_retrieval_ids_and_export(client: TestClient, setup: dict):
    run_id = make_run(setup["workspace_id"], setup["user_id"],
                      setup["dataset_id"], setup["version_id"])["run_id"]
    low = client.get(f"/api/v1/runs/{run_id}/analysis/low-score", headers=setup["auth"],
                     params={"metric_name": "faithfulness", "threshold": 0.7})
    assert low.status_code == 200, low.text
    assert low.json()["total"] == 1
    assert low.json()["items"][0]["case_id"] == "q-2"
    retrieval = client.get(f"/api/v1/runs/{run_id}/analysis/retrieval",
                           headers=setup["auth"]).json()
    assert retrieval["metric_names"]
    assert retrieval["cases"][0]["gold_chunk_ids"] == ["gold-1"]
    assert retrieval["cases"][0]["actual_chunk_ids"] == ["actual-1"]
    assert retrieval["cases"][0]["evidence_unit_ids"]
    report = generate(client, setup, run_id)
    exported = client.get(f"/api/v1/reports/{report['report_id']}/export",
                          headers=setup["auth"], params={"format": "json"})
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/json")
    assert json.loads(exported.text)["report_id"] == report["report_id"]
    page = client.get(f"/api/v1/reports/{report['report_id']}/export",
                      headers=setup["auth"], params={"format": "html"})
    assert page.status_code == 200
    assert "RAG 评测报告" in page.text and "数据限制" in page.text


def test_report_versions_and_workspace_isolation(client: TestClient, setup: dict):
    run_id = make_run(setup["workspace_id"], setup["user_id"],
                      setup["dataset_id"], setup["version_id"])["run_id"]
    first = generate(client, setup, run_id)
    second = generate(client, setup, run_id)
    assert second["report_version"] == first["report_version"] + 1
    versions = client.get(f"/api/v1/runs/{run_id}/report/versions",
                          headers=setup["auth"]).json()
    assert [item["report_version"] for item in versions["items"]] == [2, 1]
    other_ws = make_workspace()
    other_user = make_user(other_ws)
    other = {"Authorization": f"Bearer {create_access_token(
        get_settings(), other_user, other_ws, Role.ADMIN)}"}
    try:
        assert client.get(f"/api/v1/reports/{first['report_id']}",
                          headers=other).status_code == 404
    finally:
        _delete_workspace(other_ws)


def test_comparison_pairs_delta_and_exports(client: TestClient, setup: dict):
    baseline = make_run(setup["workspace_id"], setup["user_id"],
                        setup["dataset_id"], setup["version_id"])["run_id"]
    # Candidate differs by bumping faith scores through a second run.
    candidate = make_run(setup["workspace_id"], setup["user_id"],
                         setup["dataset_id"], setup["version_id"])["run_id"]
    query("UPDATE eval_metric_result SET score = score + 0.1 WHERE run_id = %s "
          "AND metric_name = 'faithfulness' AND status = 'completed'", (candidate,))
    response = client.post("/api/v1/runs/compare", headers=setup["auth"], json={
        "baseline_run_id": baseline, "candidate_run_id": candidate,
        "comparison_name": "baseline-vs-candidate"})
    assert response.status_code == 201, response.text
    body = response.json()
    faith = next(item for item in body["report_content"]["metrics"]
                 if item["metric_name"] == "faithfulness")
    assert faith["delta"] == 0.1 and faith["paired_cases"] == 2
    assert faith["improved_count"] == 2
    assert body["report_content"]["conclusion"]["improved_cases"] == 2
    assert body["case_count"] == 3
    cases = client.get(f"/api/v1/comparisons/{body['comparison_id']}/cases",
                       headers=setup["auth"], params={"change": "improved"})
    assert cases.status_code == 200
    assert cases.json()["total"] == 2
    assert cases.json()["items"][0]["baseline_answer"]
    html = client.get(f"/api/v1/comparisons/{body['comparison_id']}/export",
                      headers=setup["auth"], params={"format": "html"})
    assert html.status_code == 200 and "Baseline / Candidate" in html.text


def test_comparison_rule_mismatch_has_no_delta(client: TestClient, setup: dict):
    baseline = make_run(setup["workspace_id"], setup["user_id"],
                        setup["dataset_id"], setup["version_id"])["run_id"]
    candidate = make_run(setup["workspace_id"], setup["user_id"],
                         setup["dataset_id"], setup["version_id"])["run_id"]
    query("UPDATE eval_run SET metric_rule_versions = JSON_REPLACE("
          "metric_rule_versions, '$.faithfulness', 'deepeval-changed') "
          "WHERE id = %s", (candidate,))
    response = client.post("/api/v1/runs/compare", headers=setup["auth"], json={
        "baseline_run_id": baseline, "candidate_run_id": candidate,
        "comparison_name": "rule-mismatch"})
    assert response.status_code == 201, response.text
    body = response.json()
    faith = next(item for item in body["report_content"]["metrics"]
                 if item["metric_name"] == "faithfulness")
    assert faith["comparable"] is False and faith["delta"] is None
    case = next(item for item in body["cases"] if item["case_id"] == "q-1")
    change = next(item for item in case["metric_changes"]
                  if item["metric_name"] == "faithfulness")
    assert change["status"] == "not_comparable" and change["delta"] is None
    assert body["compatibility"]["rule_version_mismatches"] == ["faithfulness"]


def test_comparison_rejects_different_dataset(client: TestClient, setup: dict):
    baseline = make_run(setup["workspace_id"], setup["user_id"],
                        setup["dataset_id"], setup["version_id"])["run_id"]
    other_dataset, other_version = make_dataset(setup["workspace_id"], setup["user_id"])
    candidate = make_run(setup["workspace_id"], setup["user_id"],
                         other_dataset, other_version)["run_id"]
    response = client.post("/api/v1/runs/compare", headers=setup["auth"], json={
        "baseline_run_id": baseline, "candidate_run_id": candidate,
        "comparison_name": "invalid"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "comparison_incompatible"
