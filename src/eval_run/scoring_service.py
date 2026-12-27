"""Metric-result persistence, aggregation and scoring queries."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from eval_core.contracts import MetricResult
from eval_core.metrics import METRIC_SPECS
from eval_platform.config import Settings
from eval_storage.connections import build_mysql_database

from .errors import CaseNotFound, InvalidRun, RunNotFound
from .metrics import rule_versions

RUN_COLUMNS = """
    id, workspace_id, status, dataset_id, version_id, metric_names,
    metric_rule_versions, judge_model_id, judge_model_snapshot, total_cases,
    successful_cases, failed_cases, cancel_requested_at, extra
"""
CASE_COLUMNS = """
    id, run_id, workspace_id, case_id, question, expected_output, actual_output,
    golden_context, retrieval_context, evidence_knowledge, evidence_chunks,
    execution_status, failure_kind, error_message, latency_ms, extra
"""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _load(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(
        value, ensure_ascii=False, separators=(",", ":"))


class ScoringService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _db(self):
        return build_mysql_database(self.settings)

    @staticmethod
    def _fetchone(connection, sql: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            if cursor.description is None:
                return None
            columns = [item[0] for item in cursor.description]
            row = cursor.fetchone()
        return dict(zip(columns, row)) if row else None

    @classmethod
    def _fetchall(cls, connection, sql: str,
                  params: tuple[Any, ...]) -> list[dict[str, Any]]:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            columns = [item[0] for item in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    @classmethod
    def _run(cls, connection, run_id: str, workspace_id: str,
             lock: bool = False) -> dict[str, Any]:
        suffix = " FOR UPDATE" if lock else ""
        row = cls._fetchone(
            connection,
            f"SELECT {RUN_COLUMNS} FROM eval_run WHERE id = %s "
            f"AND workspace_id = %s{suffix}",
            (run_id, workspace_id),
        )
        if row is None:
            raise RunNotFound()
        return row

    @classmethod
    def _case(cls, connection, run_id: str, workspace_id: str,
              case_id: str) -> dict[str, Any]:
        row = cls._fetchone(
            connection,
            f"SELECT {CASE_COLUMNS} FROM eval_case_result WHERE run_id = %s "
            "AND case_id = %s AND workspace_id = %s LIMIT 1",
            (run_id, case_id, workspace_id),
        )
        if row is None:
            raise CaseNotFound()
        return row

    @staticmethod
    def _case_payload(row: dict[str, Any], existing: dict[str, str]) -> dict[str, Any]:
        extra = _load(row["extra"], {}) or {}
        golden = {
            "input": row["question"] or "",
            "expected_output": row["expected_output"],
            "context": _load(row["golden_context"], []) or [],
            "additional_metadata": _load(extra.get("additional_metadata"), {}) or {},
        }
        execution = {
            "actual_output": row["actual_output"] or "",
            "retrieval_context": _load(row["retrieval_context"], []) or [],
            "evidence_knowledge": row["evidence_knowledge"] or "",
            "evidence_chunks": _load(row["evidence_chunks"], []) or [],
            "retrieval_rankings": _load(extra.get("retrieval_rankings"), {}) or {},
            "token_usage": _load(extra.get("token_usage"), {}) or {},
            "execution_status": row["execution_status"],
            "failure_kind": row["failure_kind"] or "",
            "error_message": row["error_message"] or "",
            "context_scope": extra.get("context_scope") or "",
            "latency_ms": int(row["latency_ms"] or 0),
        }
        return {"case_id": str(row["case_id"]), "case_status": row["case_status"]
                if "case_status" in row else row["execution_status"],
                "execution_status": row["execution_status"], "golden": golden,
                "execution": execution, "metrics": existing}

    def plan(self, run_id: str, workspace_id: str) -> dict[str, Any]:
        with self._db().connection() as connection:
            run = self._run(connection, run_id, workspace_id)
            names = _load(run["metric_names"], []) or []
            rows = self._fetchall(
                connection,
                f"SELECT {CASE_COLUMNS} FROM eval_case_result WHERE run_id = %s "
                "AND workspace_id = %s ORDER BY batch_no ASC, created_at ASC, id ASC",
                (run_id, workspace_id),
            )
            metric_rows = self._fetchall(
                connection,
                "SELECT c.case_id, m.metric_name, m.status FROM eval_metric_result m "
                "JOIN eval_case_result c ON c.id = m.case_result_id "
                "WHERE m.run_id = %s AND m.workspace_id = %s",
                (run_id, workspace_id),
            )
            judge = self._judge_ref(connection, run, workspace_id)
        existing: dict[str, dict[str, str]] = {}
        for item in metric_rows:
            existing.setdefault(str(item["case_id"]), {})[str(item["metric_name"])] = str(item["status"])
        return {
            "run_id": run_id, "workspace_id": workspace_id, "status": run["status"],
            "cancel_requested": bool(run["cancel_requested_at"]),
            "dataset_version_id": run["version_id"], "metric_names": names,
            "metric_rule_versions": _load(run["metric_rule_versions"], {}) or {},
            "judge_model_ref": judge,
            "cases": [self._case_payload(row, existing.get(str(row["case_id"]), {}))
                      for row in rows],
        }

    def _judge_ref(self, connection, run: dict[str, Any],
                   workspace_id: str) -> dict[str, Any] | None:
        if not run["judge_model_id"]:
            return None
        row = self._fetchone(
            connection,
            "SELECT id, name, provider, base_url, model_name, params, enabled "
            "FROM eval_judge_model WHERE id = %s AND workspace_id = %s LIMIT 1",
            (run["judge_model_id"], workspace_id),
        )
        if row is None or not bool(row["enabled"]):
            return None
        params = _load(row["params"], {}) or {}
        safe = {key: params[key] for key in ("temperature", "max_tokens", "timeout")
                if key in params}
        return {"judge_model_id": str(row["id"]), "name": row["name"],
                "model_name": row["model_name"], "params": safe}

    def status(self, run_id: str, workspace_id: str) -> dict[str, Any]:
        with self._db().connection() as connection:
            run = self._run(connection, run_id, workspace_id)
            extra = _load(run["extra"], {}) or {}
            counts = self._counts(connection, run_id, workspace_id)
            metric_count = len(_load(run["metric_names"], []) or [])
        expected = int(run["total_cases"]) * metric_count
        return {
            "run_id": run_id, "status": run["status"],
            "scoring_status": extra.get("scoring_status", "pending"),
            "metric_count": metric_count, "total_cases": int(run["total_cases"]),
            "expected_results": expected, "result_count": counts["total"],
            "completed": counts["completed"], "not_applicable": counts["not_applicable"],
            "scoring_failed": counts["scoring_failed"],
            "execution_failed": counts["execution_failed"],
            "cancel_requested": bool(run["cancel_requested_at"]),
        }

    @staticmethod
    def _counts(connection, run_id: str, workspace_id: str) -> dict[str, int]:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*), "
                "COALESCE(SUM(status = 'completed'), 0), "
                "COALESCE(SUM(status = 'not_applicable'), 0), "
                "COALESCE(SUM(status = 'scoring_failed'), 0), "
                "COALESCE(SUM(status = 'execution_failed'), 0) "
                "FROM eval_metric_result WHERE run_id = %s AND workspace_id = %s",
                (run_id, workspace_id),
            )
            row = cursor.fetchone()
        return {"total": int(row[0]), "completed": int(row[1]),
                "not_applicable": int(row[2]), "scoring_failed": int(row[3]),
                "execution_failed": int(row[4])}

    def persist(self, run_id: str, workspace_id: str,
                cases: list[dict[str, Any]], worker_id: str | None = None) -> dict[str, Any]:
        rows_written = 0
        with self._db().connection() as connection:
            connection.begin()
            try:
                run = self._run(connection, run_id, workspace_id, lock=True)
                names = _load(run["metric_names"], []) or []
                versions = _load(run["metric_rule_versions"], {}) or {}
                now = _now()
                for case_payload in cases:
                    case_id = str(case_payload.get("case_id") or "")
                    case = self._case(connection, run_id, workspace_id, case_id)
                    for raw in case_payload.get("metrics") or []:
                        rows_written += self._upsert(
                            connection, run_id, workspace_id, case, raw,
                            names, versions, now,
                        )
                self._aggregate(connection, run_id, workspace_id, worker_id)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return {"written": rows_written}

    def _upsert(self, connection, run_id: str, workspace_id: str,
                case: dict[str, Any], raw: dict[str, Any],
                names: list[str], versions: dict[str, str], now: datetime) -> int:
        name = str(raw.get("metric_name") or "")
        if name not in names or name not in METRIC_SPECS:
            raise InvalidRun(f"metric {name!r} is not part of this run")
        status = str(raw.get("status") or "completed")
        if status not in {"completed", "not_applicable", "scoring_failed", "execution_failed"}:
            raise InvalidRun(f"invalid metric status {status!r}")
        version = str(raw.get("rule_version") or versions.get(name) or "")
        if version and version != versions.get(name):
            raise InvalidRun(f"metric {name!r} rule version mismatch")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM eval_metric_result WHERE case_result_id = %s "
                "AND metric_name = %s LIMIT 1",
                (case["id"], name),
            )
            existing = cursor.fetchone()
            if existing and existing[0] in {"completed", "not_applicable",
                                           "scoring_failed", "execution_failed"}:
                return 0
            cursor.execute(
                """
                INSERT INTO eval_metric_result
                    (id, run_id, case_result_id, workspace_id, metric_name,
                     metric_group, score, threshold, passed, reason, status,
                     attempt, judge_model, rule_version, context_source,
                     error_message, extra, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1,
                        %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    score = VALUES(score), threshold = VALUES(threshold),
                    passed = VALUES(passed), reason = VALUES(reason),
                    status = VALUES(status), attempt = attempt + 1,
                    judge_model = VALUES(judge_model), rule_version = VALUES(rule_version),
                    context_source = VALUES(context_source),
                    error_message = VALUES(error_message), extra = VALUES(extra),
                    updated_at = VALUES(updated_at)
                """,
                (
                    uuid.uuid4().hex, run_id, case["id"], workspace_id, name,
                    METRIC_SPECS[name].group, raw.get("score"), raw.get("threshold"),
                    None if raw.get("passed") is None else int(bool(raw.get("passed"))),
                    raw.get("reason") or "", status, raw.get("judge_model"),
                    version, METRIC_SPECS[name].context_source,
                    raw.get("error_message") or "", _json(raw.get("extra") or {}), now, now,
                ),
            )
        return 1

    def complete(self, run_id: str, workspace_id: str,
                 worker_id: str | None = None) -> dict[str, Any]:
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._run(connection, run_id, workspace_id, lock=True)
                state = self._aggregate(connection, run_id, workspace_id, worker_id)
                connection.commit()
                return state
            except Exception:
                connection.rollback()
                raise

    def _aggregate(self, connection, run_id: str, workspace_id: str,
                   worker_id: str | None) -> dict[str, Any]:
        run = self._run(connection, run_id, workspace_id)
        names = _load(run["metric_names"], []) or []
        counts = self._counts(connection, run_id, workspace_id)
        expected = int(run["total_cases"]) * len(names)
        if counts["total"] == 0:
            scoring_status = "pending"
        elif counts["total"] < expected:
            scoring_status = "running"
        elif counts["scoring_failed"] or counts["execution_failed"]:
            scoring_status = "partial"
        else:
            scoring_status = "completed"
        extra = _load(run["extra"], {}) or {}
        extra.update({"scoring_status": scoring_status,
                      "scoring_updated_at": _now().isoformat()})
        if worker_id:
            extra["scoring_worker_id"] = worker_id
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE eval_run SET completed_count = %s, not_applicable_count = %s, "
                "scoring_failed_count = %s, execution_failed_count = %s, "
                "extra = %s, updated_at = %s WHERE id = %s AND workspace_id = %s",
                (counts["completed"], counts["not_applicable"],
                 counts["scoring_failed"], counts["execution_failed"],
                 _json(extra), _now(), run_id, workspace_id),
            )
        return {"run_id": run_id, "scoring_status": scoring_status,
                "expected_results": expected, **counts}

    def heartbeat(self, run_id: str, workspace_id: str, worker_id: str | None) -> None:
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE eval_run SET heartbeat_at = %s, worker_id = COALESCE(%s, worker_id), "
                    "updated_at = %s WHERE id = %s AND workspace_id = %s",
                    (_now(), worker_id, _now(), run_id, workspace_id),
                )
            connection.commit()

    def mark_batch(self, run_id: str, workspace_id: str, batch_id: str,
                   status: str, error: str | None = None) -> None:
        if status not in {"pending", "running", "completed", "failed", "canceled", "partial"}:
            raise InvalidRun("invalid batch status")
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE eval_run_batch SET status = %s, error = %s, "
                    "finished_at = IF(%s IN ('completed','failed','canceled'), %s, finished_at), "
                    "updated_at = %s WHERE id = %s AND run_id = %s AND workspace_id = %s",
                    (status, (error or "")[:8000] or None, status, _now(), _now(),
                     batch_id, run_id, workspace_id),
                )
            connection.commit()

    def summary(self, run_id: str, workspace_id: str) -> dict[str, Any]:
        with self._db().connection() as connection:
            run = self._run(connection, run_id, workspace_id)
            names = _load(run["metric_names"], []) or []
            rows = self._fetchall(
                connection,
                "SELECT metric_name, metric_group, rule_version, "
                "COUNT(*) AS total, SUM(status = 'completed') AS scored, "
                "AVG(CASE WHEN status = 'completed' THEN score END) AS avg_score, "
                "SUM(status = 'completed' AND passed = 1) AS passed, "
                "SUM(status = 'not_applicable') AS not_applicable, "
                "SUM(status = 'scoring_failed') AS scoring_failed, "
                "SUM(status = 'execution_failed') AS execution_failed "
                "FROM eval_metric_result WHERE run_id = %s AND workspace_id = %s "
                "GROUP BY metric_name, metric_group, rule_version",
                (run_id, workspace_id),
            )
            extra = _load(run["extra"], {}) or {}
        by_name = {row["metric_name"]: row for row in rows}
        items = []
        for name in names:
            row = by_name.get(name, {})
            scored = int(row.get("scored") or 0)
            passed = int(row.get("passed") or 0)
            items.append({
                "metric_name": name,
                "metric_group": METRIC_SPECS[name].group,
                "rule_version": METRIC_SPECS[name].rule_version,
                "total": int(row.get("total") or 0), "scored": scored,
                "avg_score": None if row.get("avg_score") is None else round(float(row["avg_score"]), 6),
                "passed": passed, "pass_rate": round(passed / scored, 6) if scored else None,
                "not_applicable": int(row.get("not_applicable") or 0),
                "scoring_failed": int(row.get("scoring_failed") or 0),
                "execution_failed": int(row.get("execution_failed") or 0),
            })
        scored_values = [int(item["scored"]) for item in items]
        total_scored = sum(scored_values)
        weighted = sum(item["avg_score"] * item["scored"] for item in items
                       if item["avg_score"] is not None)
        return {
            "run_id": run_id, "status": run["status"],
            "scoring_status": extra.get("scoring_status", "pending"),
            "metric_count": len(names), "total_cases": int(run["total_cases"]),
            "scored_results": total_scored,
            "overall_avg_score": round(weighted / total_scored, 6) if total_scored else None,
            "items": items,
        }

    def results(self, run_id: str, workspace_id: str, page: int, page_size: int,
                metric_name: str | None = None, status: str | None = None) -> dict[str, Any]:
        conditions = ["m.run_id = %s", "m.workspace_id = %s"]
        params: list[Any] = [run_id, workspace_id]
        if metric_name:
            conditions.append("m.metric_name = %s")
            params.append(metric_name)
        if status:
            conditions.append("m.status = %s")
            params.append(status)
        where = " AND ".join(conditions)
        with self._db().connection() as connection:
            self._run(connection, run_id, workspace_id)
            total = self._fetchone(
                connection, f"SELECT COUNT(*) AS total FROM eval_metric_result m "
                f"WHERE {where}", tuple(params))["total"]
            rows = self._fetchall(
                connection,
                "SELECT m.id, m.run_id, c.case_id, m.metric_name, m.metric_group, "
                "m.score, m.threshold, m.passed, m.reason, m.status, m.judge_model, "
                "m.rule_version, m.context_source, m.error_message, m.extra, "
                "m.created_at, m.updated_at FROM eval_metric_result m "
                "JOIN eval_case_result c ON c.id = m.case_result_id "
                f"WHERE {where} ORDER BY c.batch_no ASC, c.created_at ASC, "
                "m.metric_name ASC LIMIT %s OFFSET %s",
                tuple(params + [page_size, (page - 1) * page_size]),
            )
        total = int(total)
        return {"items": [self._result_row(row) for row in rows], "page": page,
                "page_size": page_size, "total": total,
                "pages": (total + page_size - 1) // page_size}

    @staticmethod
    def _result_row(row: dict[str, Any]) -> dict[str, Any]:
        extra = _load(row["extra"], {}) or {}
        return {
            "result_id": str(row["id"]), "run_id": str(row["run_id"]),
            "case_id": str(row["case_id"]), "metric_name": row["metric_name"],
            "metric_group": row["metric_group"],
            "score": None if row["score"] is None else float(row["score"]),
            "threshold": None if row["threshold"] is None else float(row["threshold"]),
            "passed": None if row["passed"] is None else bool(row["passed"]),
            "reason": row["reason"] or "", "status": row["status"],
            "judge_model": row["judge_model"], "rule_version": row["rule_version"],
            "context_source": row["context_source"],
            "error_message": row["error_message"] or "",
            "token_usage": extra.get("token_usage"),
            "prompt_hash": extra.get("prompt_hash"),
            "extra": extra, "created_at": row["created_at"], "updated_at": row["updated_at"],
        }

    def case_metrics(self, run_id: str, workspace_id: str,
                     case_id: str) -> dict[str, Any]:
        with self._db().connection() as connection:
            self._run(connection, run_id, workspace_id)
            case = self._case(connection, run_id, workspace_id, case_id)
            rows = self._fetchall(
                connection,
                "SELECT m.id, m.run_id, c.case_id, m.metric_name, m.metric_group, "
                "m.score, m.threshold, m.passed, m.reason, m.status, m.judge_model, "
                "m.rule_version, m.context_source, m.error_message, m.extra, "
                "m.created_at, m.updated_at FROM eval_metric_result m "
                "JOIN eval_case_result c ON c.id = m.case_result_id "
                "WHERE m.run_id = %s AND m.workspace_id = %s AND c.case_id = %s "
                "ORDER BY m.metric_name ASC",
                (run_id, workspace_id, case_id),
            )
        return {"run_id": run_id, "case_id": case_id,
                "question": case["question"] or "",
                "items": [self._result_row(row) for row in rows]}

    def metric_cases(self, run_id: str, workspace_id: str, metric_name: str,
                     page: int, page_size: int) -> dict[str, Any]:
        if metric_name not in METRIC_SPECS:
            raise InvalidRun(f"unknown metric: {metric_name}")
        with self._db().connection() as connection:
            self._run(connection, run_id, workspace_id)
            total = self._fetchone(
                connection,
                "SELECT COUNT(*) AS total FROM eval_metric_result m "
                "WHERE m.run_id = %s AND m.workspace_id = %s AND m.metric_name = %s",
                (run_id, workspace_id, metric_name),
            )["total"]
            rows = self._fetchall(
                connection,
                "SELECT m.id, m.run_id, c.case_id, c.question, m.metric_name, "
                "m.metric_group, m.score, m.threshold, m.passed, m.reason, m.status, "
                "m.judge_model, m.rule_version, m.context_source, m.error_message, "
                "m.extra, m.created_at, m.updated_at FROM eval_metric_result m "
                "JOIN eval_case_result c ON c.id = m.case_result_id "
                "WHERE m.run_id = %s AND m.workspace_id = %s AND m.metric_name = %s "
                "ORDER BY c.batch_no ASC, c.created_at ASC LIMIT %s OFFSET %s",
                (run_id, workspace_id, metric_name, page_size, (page - 1) * page_size),
            )
        total = int(total)
        items = []
        for row in rows:
            item = self._result_row(row)
            item["question"] = row["question"] or ""
            items.append(item)
        return {"run_id": run_id, "metric_name": metric_name,
                "items": items,
                "page": page, "page_size": page_size, "total": total,
                "pages": (total + page_size - 1) // page_size}

    def judge_for_proxy(self, judge_model_id: str, workspace_id: str) -> dict[str, Any]:
        with self._db().connection() as connection:
            row = self._fetchone(
                connection,
                "SELECT id, name, provider, base_url, model_name, params, "
                "api_key_ciphertext, key_id FROM eval_judge_model "
                "WHERE id = %s AND workspace_id = %s AND enabled = 1 LIMIT 1",
                (judge_model_id, workspace_id),
            )
        if row is None:
            raise InvalidRun("judge model not found or disabled")
        return row
