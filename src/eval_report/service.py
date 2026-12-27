"""Persistent run reports, descriptive analysis and baseline/candidate comparison."""

from __future__ import annotations

import hashlib
import json
import statistics
import uuid
from datetime import datetime, timezone
from typing import Any

from eval_auth.identity import Identity
from eval_core.metrics import METRIC_SPECS
from eval_platform.config import Settings
from eval_storage.connections import build_mysql_database

from .errors import (
    ComparisonIncompatible, ComparisonInvalid, ComparisonNotFound, ReportError,
    ReportNotFound, ReportNotReady,
)
from .stats import describe, latency_summary, score_distribution

RUN_SQL = """
    SELECT r.id, r.workspace_id, r.target_id, r.target_snapshot_id, r.dataset_id,
           r.version_id, r.chat_id, r.adapter_name, r.contract_version,
           r.judge_model_id, r.judge_model_snapshot, r.metric_names,
           r.metric_rule_versions, r.status, r.case_count, r.completed_count,
           r.not_applicable_count, r.scoring_failed_count, r.execution_failed_count,
           r.batch_size, r.total_cases, r.successful_cases, r.failed_cases,
           r.pending_cases, r.progress, r.started_at, r.finished_at, r.created_at,
           r.updated_at, r.extra, d.name AS dataset_name, v.version_no,
           v.dataset_hash AS version_dataset_hash, v.file_hash, v.valid_rows,
           v.invalid_rows, v.warning_count, s.target_name, s.base_url_display,
           s.product_version, s.build_version, s.git_commit, s.api_contract_version,
           s.snapshot_status, s.dataset_hash AS snapshot_dataset_hash,
           s.config_hash, s.captured_at, s.judge_snapshot
    FROM eval_run r
    JOIN eval_dataset d ON d.id = r.dataset_id AND d.workspace_id = r.workspace_id
    JOIN eval_dataset_version v ON v.id = r.version_id AND v.workspace_id = r.workspace_id
    LEFT JOIN eval_target_snapshot s ON s.id = r.target_snapshot_id
"""
CASE_SQL = """
    SELECT c.id AS case_result_id, c.case_id, c.question, c.expected_output,
           c.actual_output, c.golden_context, c.retrieval_context,
           c.evidence_knowledge, c.evidence_chunks, c.execution_status,
           c.case_status, c.failure_kind, c.error_message, c.latency_ms,
           c.target_request_id, c.target_trace_id, c.target_http_status,
           c.execution_hash, c.finished_at, c.batch_no, c.created_at, c.extra,
           m.id AS metric_id, m.metric_name, m.metric_group, m.score, m.threshold,
           m.passed, m.reason, m.status AS metric_status, m.judge_model,
           m.rule_version, m.context_source, m.error_message AS metric_error,
           m.extra AS metric_extra
    FROM eval_case_result c
    LEFT JOIN eval_metric_result m
      ON m.case_result_id = c.id AND m.workspace_id = c.workspace_id
"""
RETRIEVAL_NAMES = tuple(
    name for name, spec in METRIC_SPECS.items() if spec.group == "retrieval"
)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _load(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return value.replace(tzinfo=timezone.utc).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")


def _score(value: Any) -> float | None:
    return None if value is None else round(float(value), 6)


def _duration_ms(start: Any, end: Any) -> int | None:
    if not start or not end:
        return None
    return max(0, int((end - start).total_seconds() * 1000))


def _text_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (int, float)):
        return [str(value)]
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, str) and item not in result:
            result.append(item)
        elif isinstance(item, (int, float)):
            result.append(str(item))
    return result


def _object_ids(items: Any, keys: tuple[str, ...]) -> list[str]:
    if not isinstance(items, list):
        return []
    result: list[str] = []
    for item in items:
        value = item if isinstance(item, str) else None
        if value is None and isinstance(item, dict):
            value = next((item[key] for key in keys if item.get(key) is not None), None)
        if value is not None and str(value) not in result:
            result.append(str(value))
    return result


def _unit_ids(groups: Any) -> list[str]:
    if groups is None:
        return []
    if isinstance(groups, dict):
        groups = list(groups.values())
    result: list[str] = []
    for group in groups if isinstance(groups, list) else []:
        if isinstance(group, dict):
            for key in ("required", "chunks", "evidence_unit_ids", "units"):
                result.extend(_text_list(group.get(key)))
        else:
            result.extend(_text_list(group))
    return list(dict.fromkeys(result))


class ReportService:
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

    @staticmethod
    def _fetchall(connection, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            columns = [item[0] for item in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    @classmethod
    def _run(cls, connection, run_id: str, workspace_id: str,
             lock: bool = False) -> dict[str, Any]:
        row = cls._fetchone(
            connection, RUN_SQL + " WHERE r.id = %s AND r.workspace_id = %s" +
            (" FOR UPDATE" if lock else ""), (run_id, workspace_id))
        if row is None:
            raise ReportNotFound("run not found")
        return row

    @classmethod
    def _cases(cls, connection, run_id: str, workspace_id: str) -> list[dict[str, Any]]:
        rows = cls._fetchall(
            connection, CASE_SQL + " WHERE c.run_id = %s AND c.workspace_id = %s "
            "ORDER BY c.batch_no ASC, c.case_id ASC, m.metric_name ASC",
            (run_id, workspace_id))
        grouped: list[dict[str, Any]] = []
        by_case: dict[str, dict[str, Any]] = {}
        for row in rows:
            case_id = str(row["case_id"])
            entry = by_case.get(case_id)
            if entry is None:
                entry = {"case": row, "metrics": []}
                by_case[case_id] = entry
                grouped.append(entry)
            if row.get("metric_id") is not None:
                entry["metrics"].append(cls._metric(row))
        return [cls._case_payload(entry["case"], entry["metrics"]) for entry in grouped]

    @staticmethod
    def _metric(row: dict[str, Any]) -> dict[str, Any]:
        extra = _load(row.get("metric_extra"), {}) or {}
        return {
            "metric_name": row["metric_name"],
            "metric_group": row["metric_group"],
            "metric_version": row["rule_version"],
            "score": _score(row["score"]),
            "threshold": _score(row["threshold"]),
            "passed": None if row["passed"] is None else bool(row["passed"]),
            "reason": row["reason"] or "",
            "status": row["metric_status"],
            "judge_model": row["judge_model"],
            "context_source": row["context_source"],
            "error_message": row["metric_error"] or "",
            "token_usage": extra.get("token_usage"),
            "prompt_hash": extra.get("prompt_hash"),
        }

    @staticmethod
    def _id_summary(metadata: dict[str, Any], chunks: list[Any]) -> dict[str, Any]:
        gold = _text_list(metadata.get("gold_chunk_ids"))
        actual = _object_ids(chunks, ("chunk_id", "id"))
        overlap = [item for item in gold if item in actual]
        return {
            "gold_chunk_ids": gold, "actual_chunk_ids": actual,
            "evidence_unit_ids": _unit_ids(metadata.get("evidence_groups")),
            "document_ids": _object_ids(chunks, ("document_id", "doc_id")),
            "id_alignment": {
                "gold_count": len(gold), "actual_count": len(actual),
                "overlap": overlap, "overlap_count": len(overlap),
                "aligned": None if not gold else bool(overlap),
            },
        }

    @classmethod
    def _case_payload(cls, row: dict[str, Any], metrics: list[dict[str, Any]]) -> dict[str, Any]:
        extra = _load(row.get("extra"), {}) or {}
        metadata = _load(extra.get("additional_metadata"), {}) or {}
        chunks = _load(row["evidence_chunks"], []) or []
        rankings = _load(extra.get("retrieval_rankings"), {}) or {}
        ids = cls._id_summary(metadata, chunks)
        statuses = {item["status"] for item in metrics}
        scoring_status = "pending"
        if statuses:
            scoring_status = ("partial" if statuses & {"scoring_failed", "execution_failed"}
                              else "completed" if statuses <= {"completed", "not_applicable"}
                              else "running")
        return {
            "case_result_id": str(row["case_result_id"]),
            "case_id": str(row["case_id"]),
            "sample_id": str(row["case_id"]),
            "sample_seq": extra.get("sample_seq"),
            "question": row["question"] or "",
            "expected_output": row["expected_output"],
            "actual_output": row["actual_output"],
            "golden_context": _load(row["golden_context"], []) or [],
            "retrieval_context": _load(row["retrieval_context"], []) or [],
            "prompt_context": row["evidence_knowledge"] or "",
            "evidence_chunks": chunks,
            "retrieval_rankings": rankings,
            **ids,
            "execution_status": row["execution_status"],
            "case_status": row["case_status"],
            "failure_kind": row["failure_kind"],
            "error_message": row["error_message"] or "",
            "scoring_status": scoring_status,
            "latency_ms": int(row["latency_ms"] or 0),
            "target_request_id": row["target_request_id"],
            "target_trace_id": row["target_trace_id"],
            "target_http_status": row["target_http_status"],
            "execution_hash": row["execution_hash"],
            "finished_at": _iso(row["finished_at"]),
            "token_usage": extra.get("token_usage"),
            "context_scope": extra.get("context_scope"),
            "metric_results": metrics,
        }

    @staticmethod
    def _dataset_info(run: dict[str, Any]) -> dict[str, Any]:
        return {
            "dataset_id": str(run["dataset_id"]), "dataset_name": run["dataset_name"],
            "version_id": str(run["version_id"]), "version_no": run.get("version_no"),
            "dataset_hash": run.get("version_dataset_hash"),
            "valid_rows": run.get("valid_rows"), "invalid_rows": run.get("invalid_rows"),
            "warning_count": run.get("warning_count"),
        }

    @staticmethod
    def _target_info(run: dict[str, Any]) -> dict[str, Any]:
        snapshot_id = run["target_snapshot_id"]
        return {
            "target_id": str(run["target_id"]), "target_name": run.get("target_name"),
            "target_snapshot_id": None if snapshot_id is None else str(snapshot_id),
            "base_url_display": run.get("base_url_display"),
            "product_version": run.get("product_version"),
            "build_version": run.get("build_version"), "git_commit": run.get("git_commit"),
            "api_contract_version": run.get("api_contract_version"),
            "snapshot_status": run.get("snapshot_status"),
            "snapshot_captured_at": _iso(run.get("captured_at")),
            "config_hash": run.get("config_hash"),
        }

    @staticmethod
    def _judge_info(run: dict[str, Any]) -> dict[str, Any]:
        snapshot = _load(run.get("judge_snapshot"), {}) or {}
        return {
            "judge_model_id": None if not run.get("judge_model_id")
            else str(run["judge_model_id"]),
            "name": snapshot.get("name"), "model_name": snapshot.get("model_name"),
            "provider": snapshot.get("provider"), "params": snapshot.get("params"),
        }

    @staticmethod
    def _basic(run: dict[str, Any]) -> dict[str, Any]:
        extra = _load(run.get("extra"), {}) or {}
        name = extra.get("name") or f"{run['dataset_name']} / {str(run['id'])[:8]}"
        return {
            "run_id": str(run["id"]), "run_name": name,
            "run_name_source": "extra.name" if extra.get("name") else "derived",
            "run_status": run["status"], "dataset": ReportService._dataset_info(run),
            "target": ReportService._target_info(run), "chat_id": run["chat_id"],
            "adapter_name": run["adapter_name"],
            "metric_names": _load(run["metric_names"], []) or [],
            "judge_model": ReportService._judge_info(run),
            "execution_times": {
                "started_at": _iso(run.get("started_at")),
                "finished_at": _iso(run.get("finished_at")),
                "total_duration_ms": _duration_ms(run.get("started_at"),
                                                   run.get("finished_at")),
            },
            "run_counts": {
                "total_cases": int(run["total_cases"]),
                "case_count": int(run["case_count"]),
                "successful_cases": int(run["successful_cases"]),
                "failed_cases": int(run["failed_cases"]),
                "pending_cases": int(run["pending_cases"]),
                "progress": float(run["progress"] or 0),
            },
        }

    @staticmethod
    def _execution(cases: list[dict[str, Any]]) -> dict[str, Any]:
        statuses = [case["execution_status"] for case in cases]
        successful = [case for case in cases if case["execution_status"] == "completed"]
        finished = sum(1 for status in statuses
                       if status in {"completed", "failed", "canceled"})
        latency = [case["latency_ms"] for case in successful]
        total = len(cases)
        return {
            "total_cases": total,
            "successful_cases": len(successful),
            "failed_cases": statuses.count("failed"),
            "pending_cases": statuses.count("pending"),
            "running_cases": statuses.count("running"),
            "canceled_cases": statuses.count("canceled"),
            "finished_cases": finished,
            "completion_rate": round(finished / total, 6) if total else None,
            "success_rate": round(len(successful) / total, 6) if total else None,
            "latency_scope": "successful_cases_with_latency",
            **latency_summary(latency),
        }

    @staticmethod
    def _metric_item(name: str, metrics: list[dict[str, Any]]) -> dict[str, Any]:
        spec = METRIC_SPECS.get(name)
        items = [item for item in metrics if item["metric_name"] == name]
        scores = [item["score"] for item in items
                  if item["status"] == "completed" and item["score"] is not None]
        passed = sum(1 for item in items
                     if item["status"] == "completed" and item["passed"] is True)
        thresholds = sorted({item["threshold"] for item in items
                             if item["threshold"] is not None})
        versions = sorted({item["metric_version"] for item in items
                           if item["metric_version"]})
        stats = describe(scores)
        return {
            "metric_name": name,
            "metric_group": spec.group if spec else (items[0]["metric_group"]
                                                      if items else None),
            "metric_version": versions[0] if len(versions) == 1 else None,
            "metric_versions": versions,
            "threshold": thresholds[0] if len(thresholds) == 1 else None,
            "total_cases": len(items),
            "scored_count": len(scores),
            "applicable_cases": sum(1 for item in items
                                    if item["status"] != "not_applicable"),
            "not_applicable_count": sum(1 for item in items
                                        if item["status"] == "not_applicable"),
            "scoring_failed_count": sum(1 for item in items
                                        if item["status"] == "scoring_failed"),
            "execution_failed_count": sum(1 for item in items
                                          if item["status"] == "execution_failed"),
            "pass_rate": round(passed / len(scores), 6) if scores else None,
            "passed_count": passed,
            **{key: stats[key] for key in ("mean", "median", "min", "max", "stddev")},
            "distribution": score_distribution(scores),
        }

    @classmethod
    def _metric_overview(cls, cases: list[dict[str, Any]],
                         names: list[str]) -> list[dict[str, Any]]:
        metrics = [item for case in cases for item in case["metric_results"]]
        return [cls._metric_item(name, metrics) for name in names]

    @staticmethod
    def _data_quality(cases: list[dict[str, Any]], overview: list[dict[str, Any]]) -> dict[str, Any]:
        aligned = [case for case in cases if case["id_alignment"]["gold_count"]]
        overlap = [case for case in aligned if case["id_alignment"]["aligned"]]
        evidence = next((item for item in overview
                         if item["metric_name"] == "evidence_groups"), None)
        key_facts = next((item for item in overview if item["metric_name"] == "key_facts"), None)
        warnings = []
        if aligned and not overlap:
            warnings.append(
                "gold_chunk_ids 与目标实际 Chunk ID 无交集；检索指标 0 分不能解释为 "
                "Target 检索能力差，需先对齐语料标识。")
        if evidence and evidence["not_applicable_count"] and not evidence["scored_count"]:
            warnings.append(
                "evidence_groups 使用 Evidence Unit ID，未与目标 Chunk ID 混用；"
                "本次全部为 not_applicable，不是 0 分。")
        if key_facts and key_facts["scored_count"] and key_facts["max"] == 0:
            warnings.append(
                "key_facts 使用严格子串匹配；改写答案可能得 0，不能据此单独判断答案质量。")
        return {
            "retrieval_id_alignment": {
                "cases_with_gold_ids": len(aligned),
                "aligned_cases": len(overlap),
                "zero_overlap_cases": len(aligned) - len(overlap),
                "id_semantics": {
                    "gold_chunk_ids": "参考 Chunk ID",
                    "actual_chunk_ids": "目标实际返回 Chunk ID",
                    "evidence_unit_ids": "Evidence Unit ID，独立标识体系",
                    "document_ids": "Document ID，独立标识体系",
                },
            },
            "warnings": warnings,
            "status_semantics": {
                "completed": "真实评分结果；score 可读",
                "not_applicable": "契约缺字段或形态不适用；score 为 null，不是 0",
                "scoring_failed": "指标调用失败；score 为 null，不参与均分",
                "execution_failed": "RAG 执行失败；score 为 null，不参与均分",
            },
        }

    @classmethod
    def _report_content(cls, run: dict[str, Any],
                        cases: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
        basic = cls._basic(run)
        names = basic["metric_names"]
        execution = cls._execution(cases)
        overview = cls._metric_overview(cases, names)
        scored = sum(item["scored_count"] for item in overview)
        weighted = sum((item["mean"] or 0) * item["scored_count"] for item in overview)
        overall = {
            "scored_results": scored,
            "overall_avg_score": round(weighted / scored, 6) if scored else None,
            "average_scope": "所有指标 completed 结果按结果数加权；"
                             "不是跨指标定义统一质量总分，NA/失败不计 0",
        }
        summary = {
            "report_type": "run", **basic, "execution": execution,
            "metrics": [{key: value for key, value in item.items()
                         if key != "distribution"} for item in overview],
            "overall": overall,
            "data_quality": cls._data_quality(cases, overview),
        }
        content = {
            **summary,
            "distributions": {item["metric_name"]: item["distribution"]
                              for item in overview},
            "case_index": [{
                "case_id": case["case_id"], "sample_id": case["sample_id"],
                "execution_status": case["execution_status"],
                "scoring_status": case["scoring_status"],
                "latency_ms": case["latency_ms"],
                "metric_scores": {item["metric_name"]: item["score"]
                                  for item in case["metric_results"]},
            } for case in cases],
            "case_count": len(cases),
            "report_schema_version": "p3.3-v1",
        }
        return summary, content

    @staticmethod
    def _report_row(connection, report_id: str,
                    workspace_id: str) -> dict[str, Any]:
        row = ReportService._fetchone(
            connection,
            "SELECT id, workspace_id, run_id, comparison_id, report_type, "
            "report_version, report_status, summary, report_content, content_hash, "
            "generated_by, generated_at, created_at FROM eval_report "
            "WHERE id = %s AND workspace_id = %s LIMIT 1",
            (report_id, workspace_id))
        if row is None:
            raise ReportNotFound()
        return row

    @staticmethod
    def _latest_report_row(connection, workspace_id: str, run_id: str,
                           report_type: str = "run",
                           comparison_id: str | None = None) -> dict[str, Any] | None:
        if comparison_id is None:
            return ReportService._fetchone(
                connection,
                "SELECT * FROM eval_report WHERE workspace_id = %s AND run_id = %s "
                "AND report_type = %s AND comparison_id IS NULL "
                "ORDER BY report_version DESC LIMIT 1",
                (workspace_id, run_id, report_type))
        return ReportService._fetchone(
            connection,
            "SELECT * FROM eval_report WHERE workspace_id = %s "
            "AND comparison_id = %s ORDER BY report_version DESC LIMIT 1",
            (workspace_id, comparison_id))

    @classmethod
    def _next_version(cls, connection, workspace_id: str, run_id: str,
                      comparison_id: str | None) -> int:
        if comparison_id is None:
            row = cls._fetchone(
                connection,
                "SELECT COALESCE(MAX(report_version), 0) AS version FROM eval_report "
                "WHERE workspace_id = %s AND run_id = %s AND report_type = 'run' "
                "AND comparison_id IS NULL", (workspace_id, run_id))
        else:
            row = cls._fetchone(
                connection,
                "SELECT COALESCE(MAX(report_version), 0) AS version FROM eval_report "
                "WHERE workspace_id = %s AND comparison_id = %s",
                (workspace_id, comparison_id))
        return int(row["version"]) + 1

    @staticmethod
    def _insert_report(connection, identity: Identity, run_id: str,
                       report_type: str, comparison_id: str | None,
                       version: int, summary: dict[str, Any],
                       content: dict[str, Any]) -> dict[str, Any]:
        report_id = uuid.uuid4().hex
        now = _now()
        encoded = _json(content)
        checksum = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO eval_report (id, workspace_id, run_id, comparison_id, "
                "report_type, report_version, report_status, summary, report_content, "
                "content_hash, generated_by, generated_at, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'ready', %s, %s, %s, %s, %s, %s, %s)",
                (report_id, identity.workspace_id, run_id, comparison_id, report_type,
                 version, _json(summary), encoded, checksum, identity.user_id, now,
                 now, now))
        return {"report_id": report_id, "report_version": version,
                "content_hash": checksum}

    def generate_run_report(self, identity: Identity, run_id: str) -> dict[str, Any]:
        with self._db().connection() as connection:
            connection.begin()
            try:
                run = self._run(connection, run_id, identity.workspace_id, lock=True)
                cases = self._cases(connection, run_id, identity.workspace_id)
                summary, content = self._report_content(run, cases)
                version = self._next_version(connection, identity.workspace_id,
                                            run_id, None)
                created = self._insert_report(
                    connection, identity, run_id, "run", None, version, summary, content)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self.get_report(identity, created["report_id"], include_cases=True)

    @staticmethod
    def _filter_cases(cases: list[dict[str, Any]], metric_name: str | None,
                      min_score: float | None, max_score: float | None,
                      execution_status: str | None) -> list[dict[str, Any]]:
        if min_score is not None and max_score is not None and min_score > max_score:
            raise ReportError("min_score must not exceed max_score")
        result = []
        for case in cases:
            if execution_status and case["execution_status"] != execution_status:
                continue
            metrics = case.get("metric_results", [])
            if metric_name:
                metrics = [item for item in metrics if item["metric_name"] == metric_name]
                if not metrics:
                    continue
            if min_score is not None or max_score is not None:
                scores = [item["score"] for item in metrics
                          if item["status"] == "completed" and item["score"] is not None]
                if not any((min_score is None or score >= min_score)
                           and (max_score is None or score <= max_score)
                           for score in scores):
                    continue
            result.append(case)
        return result

    def latest_run_report(self, identity: Identity, run_id: str,
                          include_cases: bool = False, metric_name: str | None = None,
                          min_score: float | None = None,
                          max_score: float | None = None,
                          execution_status: str | None = None) -> dict[str, Any]:
        with self._db().connection() as connection:
            self._run(connection, run_id, identity.workspace_id)
            row = self._latest_report_row(connection, identity.workspace_id, run_id)
        if row is None:
            raise ReportNotFound("run has no report; generate one first")
        return self.get_report(identity, str(row["id"]), include_cases, metric_name,
                               min_score, max_score, execution_status)

    def get_report(self, identity: Identity, report_id: str,
                   include_cases: bool = True, metric_name: str | None = None,
                   min_score: float | None = None, max_score: float | None = None,
                   execution_status: str | None = None) -> dict[str, Any]:
        with self._db().connection() as connection:
            row = self._report_row(connection, report_id, identity.workspace_id)
            if row["report_status"] != "ready":
                raise ReportNotReady(row["report_status"])
            summary = _load(row["summary"], {}) or {}
            content = _load(row["report_content"], {}) or {}
            comparison = None
            if row["comparison_id"]:
                comparison = self._comparison_row(connection, str(row["comparison_id"]),
                                                  identity.workspace_id)
                cases = (self._hydrate_comparison_cases(connection, comparison, content)
                         if include_cases else [])
            else:
                cases = (self._cases(connection, str(row["run_id"]), identity.workspace_id)
                         if include_cases else [])
                cases = self._filter_cases(cases, metric_name, min_score, max_score,
                                          execution_status)
        return {
            "report_id": str(row["id"]), "workspace_id": str(row["workspace_id"]),
            "run_id": str(row["run_id"]),
            "comparison_id": None if row["comparison_id"] is None
            else str(row["comparison_id"]), "report_type": row["report_type"],
            "report_version": int(row["report_version"]),
            "report_status": row["report_status"], "summary": summary,
            "report_content": content, "content_hash": row["content_hash"],
            "generated_by": str(row["generated_by"]),
            "generated_at": _iso(row["generated_at"]),
            "case_count": int(content.get("case_count", len(cases))),
            "returned_case_count": len(cases),
            "cases": cases,
            "comparison": comparison,
        }

    def report_versions(self, identity: Identity, run_id: str) -> dict[str, Any]:
        with self._db().connection() as connection:
            self._run(connection, run_id, identity.workspace_id)
            rows = self._fetchall(
                connection,
                "SELECT id, report_version, report_status, generated_at, content_hash "
                "FROM eval_report WHERE workspace_id = %s AND run_id = %s "
                "AND report_type = 'run' ORDER BY report_version DESC",
                (identity.workspace_id, run_id))
        return {"run_id": run_id, "items": [{
            "report_id": str(row["id"]), "report_version": int(row["report_version"]),
            "report_status": row["report_status"],
            "generated_at": _iso(row["generated_at"]),
            "content_hash": row["content_hash"]} for row in rows]}

    @staticmethod
    def _comparison_row(connection, comparison_id: str,
                        workspace_id: str) -> dict[str, Any]:
        row = ReportService._fetchone(
            connection,
            "SELECT id, workspace_id, comparison_name, baseline_run_id, "
            "candidate_run_id, status, compatibility, summary, report_id, "
            "created_by, created_at, updated_at FROM eval_run_comparison "
            "WHERE id = %s AND workspace_id = %s LIMIT 1",
            (comparison_id, workspace_id))
        if row is None:
            raise ComparisonNotFound()
        return row

    @staticmethod
    def _scores(cases: list[dict[str, Any]], name: str) -> dict[str, float]:
        result = {}
        for case in cases:
            for metric in case["metric_results"]:
                if (metric["metric_name"] == name and metric["status"] == "completed"
                        and metric["score"] is not None):
                    result[case["case_id"]] = metric["score"]
        return result

    @classmethod
    def _compare_metric(cls, name: str, base: list[dict[str, Any]],
                        candidate: list[dict[str, Any]],
                        base_versions: dict[str, Any],
                        candidate_versions: dict[str, Any]) -> dict[str, Any]:
        b_scores = cls._scores(base, name)
        c_scores = cls._scores(candidate, name)
        paired = sorted(set(b_scores) & set(c_scores))
        b_version = base_versions.get(name)
        c_version = candidate_versions.get(name)
        matched = b_version == c_version
        deltas = [c_scores[key] - b_scores[key] for key in paired] if matched else []
        b_avg = round(statistics.fmean(b_scores.values()), 6) if b_scores else None
        c_avg = round(statistics.fmean(c_scores.values()), 6) if c_scores else None
        b_paired = round(statistics.fmean([b_scores[k] for k in paired]), 6) if paired else None
        c_paired = round(statistics.fmean([c_scores[k] for k in paired]), 6) if paired else None
        delta = round(statistics.fmean(deltas), 6) if deltas else None
        relative = (None if delta is None or not b_paired
                    else round(delta / b_paired, 6))
        return {
            "metric_name": name, "metric_group": METRIC_SPECS[name].group
            if name in METRIC_SPECS else None,
            "baseline_metric_version": b_version,
            "candidate_metric_version": c_version,
            "metric_version_match": matched,
            "baseline_avg_score": b_avg, "candidate_avg_score": c_avg,
            "paired_baseline_avg": b_paired, "paired_candidate_avg": c_paired,
            "delta": delta, "relative_delta": relative,
            "delta_scope": "paired_cases_completed_only",
            "baseline_valid_samples": len(b_scores),
            "candidate_valid_samples": len(c_scores), "paired_cases": len(paired),
            "only_baseline_cases": len(set(b_scores) - set(c_scores)),
            "only_candidate_cases": len(set(c_scores) - set(b_scores)),
            "improved_count": sum(1 for value in deltas if value > 1e-9),
            "regressed_count": sum(1 for value in deltas if value < -1e-9),
            "unchanged_count": sum(1 for value in deltas if abs(value) <= 1e-9),
            "comparable": bool(paired) and matched,
        }

    @staticmethod
    def _all_scores(case: dict[str, Any]) -> dict[str, float]:
        return {item["metric_name"]: item["score"] for item in case["metric_results"]
                if item["status"] == "completed" and item["score"] is not None}

    @classmethod
    def _case_pairs(cls, base: list[dict[str, Any]], candidate: list[dict[str, Any]],
                    names: list[str], b_rules: dict[str, Any] | None = None,
                    c_rules: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        b_cases = {case["case_id"]: case for case in base}
        c_cases = {case["case_id"]: case for case in candidate}
        b_rules, c_rules = b_rules or {}, c_rules or {}
        pairs = []
        for case_id in sorted(set(b_cases) | set(c_cases)):
            b_scores = cls._all_scores(b_cases.get(case_id, {"metric_results": []}))
            c_scores = cls._all_scores(c_cases.get(case_id, {"metric_results": []}))
            changes = []
            for name in names:
                if name not in b_scores and name not in c_scores:
                    continue
                bs, cs = b_scores.get(name), c_scores.get(name)
                matched = b_rules.get(name) == c_rules.get(name)
                changes.append({
                    "metric_name": name, "baseline_score": bs,
                    "candidate_score": cs,
                    "delta": (None if bs is None or cs is None or not matched
                              else round(cs - bs, 6)),
                    "status": ("paired" if bs is not None and cs is not None and matched
                               else "not_comparable" if not matched
                               else "baseline_only" if cs is None else "candidate_only"),
                })
            deltas = [item["delta"] for item in changes if item["delta"] is not None]
            if not deltas:
                change = "unmatched"
            elif any(value > 1e-9 for value in deltas) and any(value < -1e-9 for value in deltas):
                change = "mixed"
            elif any(value > 1e-9 for value in deltas):
                change = "improved"
            elif any(value < -1e-9 for value in deltas):
                change = "regressed"
            else:
                change = "same"
            pairs.append({
                "case_id": case_id, "change": change,
                "baseline_execution_status": b_cases.get(case_id, {}).get("execution_status"),
                "candidate_execution_status": c_cases.get(case_id, {}).get("execution_status"),
                "baseline_scoring_status": b_cases.get(case_id, {}).get("scoring_status"),
                "candidate_scoring_status": c_cases.get(case_id, {}).get("scoring_status"),
                "metric_changes": changes,
                "baseline_metric_scores": b_scores, "candidate_metric_scores": c_scores,
            })
        return pairs

    @staticmethod
    def _compatibility(base_run: dict[str, Any], cand_run: dict[str, Any],
                       base: list[dict[str, Any]], candidate: list[dict[str, Any]],
                       names: list[str]) -> dict[str, Any]:
        b_names = _load(base_run["metric_names"], []) or []
        c_names = _load(cand_run["metric_names"], []) or []
        b_cases = {case["case_id"] for case in base}
        c_cases = {case["case_id"] for case in candidate}
        b_judge = (_load(base_run.get("judge_snapshot"), {}) or {}).get("model_name")
        c_judge = (_load(cand_run.get("judge_snapshot"), {}) or {}).get("model_name")
        b_rules = _load(base_run["metric_rule_versions"], {}) or {}
        c_rules = _load(cand_run["metric_rule_versions"], {}) or {}
        mismatches = [name for name in names if b_rules.get(name) != c_rules.get(name)]
        result = {
            "dataset_match": str(base_run["dataset_id"]) == str(cand_run["dataset_id"]),
            "version_match": str(base_run["version_id"]) == str(cand_run["version_id"]),
            "common_case_count": len(b_cases & c_cases),
            "baseline_case_count": len(b_cases), "candidate_case_count": len(c_cases),
            "only_baseline_cases": sorted(b_cases - c_cases),
            "only_candidate_cases": sorted(c_cases - b_cases),
            "metric_names": names,
            "common_metrics": [name for name in names if name in b_names and name in c_names],
            "only_baseline_metrics": [name for name in b_names if name not in c_names],
            "only_candidate_metrics": [name for name in c_names if name not in b_names],
            "rule_version_mismatches": mismatches,
            "judge_models": {"baseline": b_judge, "candidate": c_judge},
            "judge_model_match": b_judge == c_judge,
        }
        warnings = []
        if mismatches:
            warnings.append("指标版本不一致，相关指标不计算 delta")
        if b_judge != c_judge:
            warnings.append("两次 Run 使用不同 Judge 模型或 Prompt 版本，对比需标注")
        if not result["common_case_count"]:
            warnings.append("没有可配对的 Case")
        return {**result, "warnings": warnings}

    @staticmethod
    def _conclusion(metrics: list[dict[str, Any]],
                    pairs: list[dict[str, Any]]) -> dict[str, Any]:
        counts = {key: sum(1 for pair in pairs if pair["change"] == key)
                  for key in ("improved", "regressed", "same", "mixed", "unmatched")}
        return {
            "improved_metrics": [item["metric_name"] for item in metrics
                                 if item["delta"] is not None and item["delta"] > 1e-9],
            "regressed_metrics": [item["metric_name"] for item in metrics
                                  if item["delta"] is not None and item["delta"] < -1e-9],
            "unchanged_metrics": [item["metric_name"] for item in metrics
                                  if item["delta"] is not None and abs(item["delta"]) <= 1e-9],
            "not_comparable_metrics": [item["metric_name"] for item in metrics
                                       if not item["comparable"]],
            "improved_cases": counts["improved"], "regressed_cases": counts["regressed"],
            "same_cases": counts["same"], "mixed_cases": counts["mixed"],
            "unmatched_cases": counts["unmatched"],
        }

    @classmethod
    def _comparison_content(cls, base_run: dict[str, Any], cand_run: dict[str, Any],
                            base: list[dict[str, Any]], candidate: list[dict[str, Any]],
                            name: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        b_names = _load(base_run["metric_names"], []) or []
        c_names = _load(cand_run["metric_names"], []) or []
        names = list(dict.fromkeys(b_names + c_names))
        b_rules = _load(base_run["metric_rule_versions"], {}) or {}
        c_rules = _load(cand_run["metric_rule_versions"], {}) or {}
        compatibility = cls._compatibility(base_run, cand_run, base, candidate, names)
        metrics = [cls._compare_metric(item, base, candidate, b_rules, c_rules)
                   for item in names]
        pairs = cls._case_pairs(base, candidate, names, b_rules, c_rules)
        summary = {
            "report_type": "comparison", "comparison_name": name,
            "baseline": cls._side_summary(base_run, base),
            "candidate": cls._side_summary(cand_run, candidate),
            "compatibility": compatibility, "metrics": metrics,
            "conclusion": cls._conclusion(metrics, pairs),
        }
        content = {**summary, "case_pairs": pairs, "report_schema_version": "p3.3-v1"}
        return summary, content, compatibility

    @classmethod
    def _side_summary(cls, run: dict[str, Any],
                      cases: list[dict[str, Any]]) -> dict[str, Any]:
        basic = cls._basic(run)
        overview = cls._metric_overview(cases, basic["metric_names"])
        scored = sum(item["scored_count"] for item in overview)
        weighted = sum((item["mean"] or 0) * item["scored_count"] for item in overview)
        return {
            **basic, "execution": cls._execution(cases),
            "metrics": [{key: value for key, value in item.items()
                         if key != "distribution"} for item in overview],
            "overall": {"scored_results": scored,
                        "overall_avg_score": round(weighted / scored, 6) if scored else None},
        }

    @staticmethod
    def _insert_comparison(connection, identity: Identity, payload,
                           compatibility: dict[str, Any],
                           summary: dict[str, Any]) -> str:
        comparison_id = uuid.uuid4().hex
        now = _now()
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO eval_run_comparison (id, workspace_id, comparison_name, "
                "baseline_run_id, candidate_run_id, status, compatibility, summary, "
                "created_by, created_at, updated_at) VALUES "
                "(%s, %s, %s, %s, %s, 'ready', %s, %s, %s, %s, %s)",
                (comparison_id, identity.workspace_id, payload.comparison_name,
                 payload.baseline_run_id, payload.candidate_run_id,
                 _json(compatibility), _json(summary), identity.user_id, now, now))
        return comparison_id

    def create_comparison(self, identity: Identity, payload) -> dict[str, Any]:
        if payload.baseline_run_id == payload.candidate_run_id:
            raise ComparisonInvalid("baseline and candidate must be different runs")
        with self._db().connection() as connection:
            connection.begin()
            try:
                base_run = self._run(connection, payload.baseline_run_id,
                                     identity.workspace_id, lock=True)
                cand_run = self._run(connection, payload.candidate_run_id,
                                     identity.workspace_id, lock=True)
                if (str(base_run["dataset_id"]) != str(cand_run["dataset_id"])
                        or str(base_run["version_id"]) != str(cand_run["version_id"])):
                    raise ComparisonIncompatible(
                        "baseline and candidate must use the same dataset version")
                base = self._cases(connection, payload.baseline_run_id,
                                   identity.workspace_id)
                candidate = self._cases(connection, payload.candidate_run_id,
                                        identity.workspace_id)
                summary, content, compatibility = self._comparison_content(
                    base_run, cand_run, base, candidate, payload.comparison_name)
                comparison_id = self._insert_comparison(
                    connection, identity, payload, compatibility, summary)
                version = self._next_version(
                    connection, identity.workspace_id, payload.candidate_run_id,
                    comparison_id)
                report = self._insert_report(
                    connection, identity, payload.candidate_run_id, "comparison",
                    comparison_id, version, summary, content)
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE eval_run_comparison SET report_id = %s WHERE id = %s "
                        "AND workspace_id = %s",
                        (report["report_id"], comparison_id, identity.workspace_id))
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self.get_comparison(identity, comparison_id, include_cases=True)

    def list_comparisons(self, identity: Identity, page: int,
                         page_size: int) -> dict[str, Any]:
        offset = (page - 1) * page_size
        with self._db().connection() as connection:
            total_row = self._fetchone(
                connection,
                "SELECT COUNT(*) AS total FROM eval_run_comparison "
                "WHERE workspace_id = %s", (identity.workspace_id,))
            rows = self._fetchall(
                connection,
                "SELECT c.id, c.comparison_name, c.baseline_run_id, "
                "c.candidate_run_id, c.status, c.compatibility, c.summary, "
                "c.report_id, c.created_at, r.report_version, r.content_hash "
                "FROM eval_run_comparison c LEFT JOIN eval_report r "
                "ON r.id = c.report_id AND r.workspace_id = c.workspace_id "
                "WHERE c.workspace_id = %s ORDER BY c.created_at DESC "
                "LIMIT %s OFFSET %s",
                (identity.workspace_id, page_size, offset))
        total = int(total_row["total"] or 0) if total_row else 0
        return {
            "items": [{
                "comparison_id": str(row["id"]),
                "comparison_name": row["comparison_name"],
                "baseline_run_id": str(row["baseline_run_id"]),
                "candidate_run_id": str(row["candidate_run_id"]),
                "status": row["status"], "report_id": str(row["report_id"]),
                "report_version": row["report_version"],
                "content_hash": row["content_hash"],
                "created_at": _iso(row["created_at"]),
                "compatibility": _load(row["compatibility"], {}),
                "summary": _load(row["summary"], {}),
            } for row in rows],
            "page": page, "page_size": page_size, "total": total,
            "pages": (total + page_size - 1) // page_size,
        }

    def get_comparison(self, identity: Identity, comparison_id: str,
                       include_cases: bool = True) -> dict[str, Any]:
        with self._db().connection() as connection:
            row = self._comparison_row(connection, comparison_id, identity.workspace_id)
            report = self._latest_report_row(
                connection, identity.workspace_id, str(row["candidate_run_id"]),
                "comparison", comparison_id)
            if report is None:
                raise ReportNotReady("comparison report is missing")
            content = _load(report["report_content"], {}) or {}
            cases = (self._hydrate_comparison_cases(connection, row, content)
                     if include_cases else [])
        return {
            "comparison_id": str(row["id"]), "workspace_id": str(row["workspace_id"]),
            "comparison_name": row["comparison_name"],
            "baseline_run_id": str(row["baseline_run_id"]),
            "candidate_run_id": str(row["candidate_run_id"]),
            "status": row["status"], "compatibility": _load(row["compatibility"], {}),
            "summary": _load(row["summary"], {}),
            "report_id": str(report["id"]), "report_version": int(report["report_version"]),
            "report_status": report["report_status"],
            "generated_at": _iso(report["generated_at"]),
            "content_hash": report["content_hash"], "report_content": content,
            "case_count": int(content.get("case_count", len(content.get("case_pairs", [])))),
            "cases": cases,
        }

    @classmethod
    def _hydrate_comparison_cases(cls, connection, row: dict[str, Any],
                                  content: dict[str, Any]) -> list[dict[str, Any]]:
        base = {case["case_id"]: case for case in cls._cases(
            connection, str(row["baseline_run_id"]), str(row["workspace_id"]))}
        candidate = {case["case_id"]: case for case in cls._cases(
            connection, str(row["candidate_run_id"]), str(row["workspace_id"]))}
        result = []
        for pair in content.get("case_pairs", []):
            item = dict(pair)
            b = base.get(str(pair["case_id"]))
            c = candidate.get(str(pair["case_id"]))
            item["question"] = (b or c or {}).get("question", "")
            item["baseline_answer"] = (b or {}).get("actual_output")
            item["candidate_answer"] = (c or {}).get("actual_output")
            item["baseline_expected_output"] = (b or {}).get("expected_output")
            item["candidate_expected_output"] = (c or {}).get("expected_output")
            item["baseline_evidence"] = (b or {}).get("evidence_chunks", [])
            item["candidate_evidence"] = (c or {}).get("evidence_chunks", [])
            item["baseline_ids"] = (b or {}).get("id_alignment")
            item["candidate_ids"] = (c or {}).get("id_alignment")
            result.append(item)
        return result

    def comparison_cases(self, identity: Identity, comparison_id: str,
                         page: int, page_size: int, change: str | None = None,
                         metric_name: str | None = None) -> dict[str, Any]:
        data = self.get_comparison(identity, comparison_id, include_cases=True)
        items = data["cases"]
        if change:
            items = [item for item in items if item["change"] == change]
        if metric_name:
            items = [item for item in items
                     if any(change["metric_name"] == metric_name
                            for change in item["metric_changes"])]
        total = len(items)
        start = (page - 1) * page_size
        return {"comparison_id": comparison_id, "items": items[start:start + page_size],
                "page": page, "page_size": page_size, "total": total,
                "pages": (total + page_size - 1) // page_size}

    @staticmethod
    def _analysis_item(case: dict[str, Any], metric: dict[str, Any]) -> dict[str, Any]:
        return {
            "case_id": case["case_id"], "sample_id": case["sample_id"],
            "question": case["question"], "actual_output": case["actual_output"],
            "expected_output": case["expected_output"],
            "score": metric["score"], "status": metric["status"],
            "reason": metric["reason"], "judge_model": metric["judge_model"],
            "metric_name": metric["metric_name"],
            "evidence_chunks": case["evidence_chunks"],
            "retrieval_context": case["retrieval_context"],
            "retrieval_rankings": case["retrieval_rankings"],
            "gold_chunk_ids": case["gold_chunk_ids"],
            "actual_chunk_ids": case["actual_chunk_ids"],
            "evidence_unit_ids": case["evidence_unit_ids"],
            "document_ids": case["document_ids"],
            "id_alignment": case["id_alignment"],
            "execution_status": case["execution_status"],
            "scoring_status": case["scoring_status"], "latency_ms": case["latency_ms"],
        }

    def low_score_cases(self, identity: Identity, run_id: str, metric_name: str,
                        threshold: float, page: int, page_size: int,
                        order: str = "asc") -> dict[str, Any]:
        with self._db().connection() as connection:
            run = self._run(connection, run_id, identity.workspace_id)
            names = _load(run["metric_names"], []) or []
            if metric_name not in names or metric_name not in METRIC_SPECS:
                raise ReportError(f"metric is not part of this run: {metric_name}")
            cases = self._cases(connection, run_id, identity.workspace_id)
        items = []
        for case in cases:
            for metric in case["metric_results"]:
                if (metric["metric_name"] == metric_name
                        and metric["status"] == "completed"
                        and metric["score"] is not None
                        and metric["score"] < threshold):
                    items.append(self._analysis_item(case, metric))
        items.sort(key=lambda item: item["score"], reverse=order == "desc")
        total = len(items)
        start = (page - 1) * page_size
        return {"run_id": run_id, "metric_name": metric_name,
                "threshold": threshold, "order": order,
                "items": items[start:start + page_size], "page": page,
                "page_size": page_size, "total": total,
                "pages": (total + page_size - 1) // page_size}

    def retrieval_analysis(self, identity: Identity, run_id: str,
                           metric_name: str | None = None) -> dict[str, Any]:
        wanted = ([metric_name] if metric_name else
                  list(RETRIEVAL_NAMES) + ["contextual_precision", "contextual_recall"])
        with self._db().connection() as connection:
            run = self._run(connection, run_id, identity.workspace_id)
            names = _load(run["metric_names"], []) or []
            cases = self._cases(connection, run_id, identity.workspace_id)
        if metric_name and metric_name not in names:
            raise ReportError(f"metric is not part of this run: {metric_name}")
        selected = [name for name in wanted if name in names]
        overview = self._metric_overview(cases, selected)
        items = []
        for case in cases:
            scores = {item["metric_name"]: item["score"] for item in case["metric_results"]
                      if item["metric_name"] in selected}
            if not scores:
                continue
            items.append({
                "case_id": case["case_id"], "sample_id": case["sample_id"],
                "question": case["question"], "metric_scores": scores,
                "gold_chunk_ids": case["gold_chunk_ids"],
                "actual_chunk_ids": case["actual_chunk_ids"],
                "evidence_unit_ids": case["evidence_unit_ids"],
                "document_ids": case["document_ids"],
                "id_alignment": case["id_alignment"],
                "evidence_chunks": case["evidence_chunks"],
                "retrieval_context": case["retrieval_context"],
                "retrieval_rankings": case["retrieval_rankings"],
            })
        return {"run_id": run_id, "metric_names": selected,
                "metrics": overview, "cases": items,
                "id_semantics": {
                    "gold_chunk_ids": "参考 Chunk ID",
                    "actual_chunk_ids": "目标实际返回 Chunk ID",
                    "evidence_unit_ids": "Evidence Unit ID（独立）",
                    "document_ids": "Document ID（独立）",
                }}
