"""Workspace-scoped EvalRun creation, snapshots, querying and cancellation."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse, urlunparse

import pymysql

from eval_auth.identity import Identity
from eval_auth.permissions import WorkspaceAccessDenied
from eval_dataset.errors import DatasetError
from eval_dataset.service import DatasetService
from eval_platform.config import Settings
from eval_storage.connections import build_mysql_database
from eval_target.adapters import LEGACY_ADAPTER
from eval_target.crypto import encrypt_credential
from eval_target.errors import TargetError
from eval_target.models import Target
from eval_target.service import TargetService

from .errors import (
    CaseNotFound,
    InvalidRun,
    RunChatUnavailable,
    RunConflict,
    RunDatasetUnavailable,
    RunNotFound,
    RunTargetUnavailable,
)
from .metrics import rule_versions, validate_metric_names
from .models import (
    BatchRecord,
    CasePage,
    CaseRecord,
    RunPage,
    RunProgress,
    RunRecord,
    TargetSnapshot,
)

RUN_COLUMNS = """
    r.id, r.workspace_id, r.target_id, r.target_snapshot_id, r.dataset_id,
    r.version_id, r.chat_id, r.adapter_name, r.contract_version, r.judge_model_id,
    r.metric_names, r.metric_rule_versions, r.status, r.case_count,
    r.completed_count, r.not_applicable_count, r.scoring_failed_count,
    r.execution_failed_count, r.batch_size, r.total_cases, r.finished_cases,
    r.successful_cases, r.failed_cases, r.pending_cases, r.progress,
    r.started_at, r.finished_at, r.cancel_requested_at, r.worker_id, r.error,
    r.extra, r.created_by, r.created_at, r.updated_at
"""

SNAPSHOT_COLUMNS = """
    id, run_id, workspace_id, target_id, target_name, base_url_display,
    product_version, build_version, git_commit, api_contract_version,
    capabilities_json, chat_id, assistant_name, prompt_ciphertext, prompt_key_id,
    prompt_hash, model_json, generation_json, retrieval_json, kbs_json,
    config_hash, dataset_hash,
    metric_rule_versions, judge_snapshot, platform_version, snapshot_status,
    unavailable_fields, snapshot_origin, captured_at
"""

BATCH_COLUMNS = """
    id, run_id, workspace_id, batch_no, case_ids, status, attempt, message_id,
    dispatched_at, finished_at, error, created_at, updated_at
"""

CASE_COLUMNS = """
    id, run_id, workspace_id, target_id, case_id, question, expected_output,
    actual_output, golden_context, retrieval_context, evidence_knowledge,
    evidence_chunks, execution_status, failure_kind, case_status, batch_no,
    attempt, execution_hash, target_request_id, target_http_status,
    target_trace_id, latency_ms, error_message, extra, finished_at,
    created_at, updated_at
"""

TERMINAL_RUN = {"completed", "partial", "failed", "canceled"}
TERMINAL_CASE = {"completed", "failed", "canceled"}
SUCCESS = {"completed"}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _json(value: Any) -> str | None:
    if value is None:
        return None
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


def _hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _display_url(value: str) -> str:
    parsed = urlparse(value)
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))


def _run_from_row(row: dict[str, Any]) -> RunRecord:
    return RunRecord(
        run_id=str(row["id"]),
        workspace_id=str(row["workspace_id"]),
        target_id=str(row["target_id"]),
        target_snapshot_id=row["target_snapshot_id"],
        dataset_id=str(row["dataset_id"]),
        version_id=str(row["version_id"]),
        chat_id=str(row["chat_id"]),
        adapter_name=str(row["adapter_name"]),
        contract_version=row["contract_version"],
        judge_model_id=row["judge_model_id"],
        metric_names=_load(row["metric_names"], []) or [],
        metric_rule_versions=_load(row["metric_rule_versions"], {}) or {},
        status=str(row["status"]),
        case_count=int(row["case_count"]),
        completed_count=int(row["completed_count"]),
        not_applicable_count=int(row["not_applicable_count"]),
        scoring_failed_count=int(row["scoring_failed_count"]),
        execution_failed_count=int(row["execution_failed_count"]),
        batch_size=int(row["batch_size"]),
        total_cases=int(row["total_cases"]),
        finished_cases=int(row["finished_cases"]),
        successful_cases=int(row["successful_cases"]),
        failed_cases=int(row["failed_cases"]),
        pending_cases=int(row["pending_cases"]),
        progress=float(row["progress"]),
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        cancel_requested_at=row["cancel_requested_at"],
        worker_id=row["worker_id"],
        error=row["error"],
        extra=_load(row["extra"], {}) or {},
        created_by=str(row["created_by"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _snapshot_from_row(row: dict[str, Any]) -> TargetSnapshot:
    return TargetSnapshot(
        snapshot_id=str(row["id"]),
        run_id=str(row["run_id"]),
        workspace_id=str(row["workspace_id"]),
        target_id=str(row["target_id"]),
        target_name=str(row["target_name"]),
        base_url_display=str(row["base_url_display"]),
        product_version=row["product_version"],
        build_version=row["build_version"],
        git_commit=row["git_commit"],
        api_contract_version=row["api_contract_version"],
        capabilities=_load(row["capabilities_json"]),
        chat_id=row["chat_id"],
        assistant_name=row["assistant_name"],
        prompt_ciphertext=row["prompt_ciphertext"],
        prompt_key_id=row["prompt_key_id"],
        prompt_hash=row["prompt_hash"],
        model=_load(row["model_json"]),
        generation=_load(row["generation_json"]),
        retrieval=_load(row["retrieval_json"]),
        kbs=_load(row["kbs_json"]),
        config_hash=row["config_hash"],
        dataset_hash=row["dataset_hash"],
        metric_rule_versions=_load(row["metric_rule_versions"]),
        judge_snapshot=_load(row["judge_snapshot"]),
        platform_version=row["platform_version"],
        snapshot_status=str(row["snapshot_status"]),
        unavailable_fields=_load(row["unavailable_fields"], []) or [],
        snapshot_origin=str(row["snapshot_origin"]),
        captured_at=row["captured_at"],
    )


def _batch_from_row(row: dict[str, Any]) -> BatchRecord:
    return BatchRecord(
        batch_id=str(row["id"]),
        run_id=str(row["run_id"]),
        workspace_id=str(row["workspace_id"]),
        batch_no=int(row["batch_no"]),
        case_ids=_load(row["case_ids"], []) or [],
        status=str(row["status"]),
        attempt=int(row["attempt"]),
        message_id=row["message_id"],
        dispatched_at=row["dispatched_at"],
        finished_at=row["finished_at"],
        error=row["error"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _case_from_row(row: dict[str, Any]) -> CaseRecord:
    return CaseRecord(
        case_result_id=str(row["id"]),
        run_id=str(row["run_id"]),
        workspace_id=str(row["workspace_id"]),
        target_id=str(row["target_id"]),
        case_id=str(row["case_id"]),
        question=str(row["question"] or ""),
        expected_output=row["expected_output"],
        actual_output=row["actual_output"],
        golden_context=_load(row["golden_context"]),
        retrieval_context=_load(row["retrieval_context"]),
        evidence_knowledge=row["evidence_knowledge"],
        evidence_chunks=_load(row["evidence_chunks"]),
        execution_status=str(row["execution_status"]),
        failure_kind=row["failure_kind"],
        case_status=str(row["case_status"]),
        batch_no=int(row["batch_no"]),
        attempt=int(row["attempt"]),
        execution_hash=row["execution_hash"],
        target_request_id=row["target_request_id"],
        target_http_status=row["target_http_status"],
        target_trace_id=row["target_trace_id"],
        latency_ms=int(row["latency_ms"]),
        error_message=row["error_message"],
        extra=_load(row["extra"], {}) or {},
        finished_at=row["finished_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class RunService:
    def __init__(
        self,
        settings: Settings,
        target_service: TargetService | None = None,
        dataset_service: DatasetService | None = None,
    ) -> None:
        self.settings = settings
        self.targets = target_service or TargetService(settings)
        self.datasets = dataset_service or DatasetService(settings)

    def _db(self):
        return build_mysql_database(self.settings)

    @staticmethod
    def _fetchone(connection, sql: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            if cursor.description is None:
                return None
            columns = [description[0] for description in cursor.description]
            row = cursor.fetchone()
        return dict(zip(columns, row)) if row else None

    @staticmethod
    def _fetchall(connection, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            columns = [description[0] for description in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    @staticmethod
    def _audit(connection, identity: Identity, action: str, run_id: str,
               target_id: str | None, detail: dict[str, Any], now: datetime,
               ip: str | None = None, user_agent: str | None = None) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO eval_audit_log
                    (workspace_id, actor_id, actor_type, action, resource_type,
                     resource_id, target_id, run_id, detail, ip, user_agent, created_at)
                VALUES (%s, %s, 'user', %s, 'eval_run', %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    identity.workspace_id, identity.user_id, action, run_id,
                    target_id, run_id, _json(detail),
                    (ip or "")[:64] or None, (user_agent or "")[:255] or None, now,
                ),
            )

    def _workspace(self, connection, workspace_id: str) -> None:
        row = self._fetchone(
            connection,
            "SELECT id FROM workspace WHERE id = %s AND status = 1 LIMIT 1",
            (workspace_id,),
        )
        if row is None:
            raise WorkspaceAccessDenied()

    def create_run(self, identity: Identity, payload: Any, ip: str | None = None,
                   user_agent: str | None = None) -> tuple[RunRecord, TargetSnapshot]:
        names = validate_metric_names(list(payload.metric_names))
        target, chat, kbs = self._target_context(identity, payload.target_id, payload.chat_id)
        version, samples = self._dataset_context(
            identity, payload.dataset_id, payload.version_id
        )
        judge = self._judge_snapshot(identity.workspace_id, payload.judge_model_id)
        snapshot = self._build_snapshot(
            identity, target, chat, kbs, version, names, judge
        )
        run = self._persist_run(
            identity, payload, target, version, samples, snapshot, names, ip, user_agent
        )
        return run, snapshot

    def _target_context(self, identity: Identity, target_id: str,
                        chat_id: str) -> tuple[Target, dict[str, Any], list[dict[str, Any]]]:
        try:
            target = self.targets.get_target(identity, target_id)
        except TargetError as exc:
            if exc.code == "target_not_found":
                raise RunNotFound("target not found") from exc
            raise RunTargetUnavailable(str(exc)) from exc
        if not target.enabled:
            raise RunTargetUnavailable("target is disabled")
        if target.health_status != "ok" or not target.capabilities:
            try:
                self.targets.probe(identity, target_id, True, None, None)
                target = self.targets.get_target(identity, target_id)
            except TargetError as exc:
                raise RunTargetUnavailable(str(exc)) from exc
        execute = (target.capabilities or {}).get("execute")
        if not isinstance(execute, dict) or not execute.get("supported"):
            raise RunTargetUnavailable("target does not support execution")
        try:
            chat = self.targets.get_chat(identity, target_id, chat_id)
        except TargetError as exc:
            if exc.code == "target_not_found":
                raise RunChatUnavailable("chat not found") from exc
            raise RunChatUnavailable(str(exc)) from exc
        try:
            kbs = self.targets.list_kbs(identity, target_id, 1, 100).get("items", [])
        except TargetError:
            kbs = []
        return target, chat, kbs

    def _dataset_context(self, identity: Identity, dataset_id: str,
                         version_id: str) -> tuple[Any, list[dict[str, Any]]]:
        try:
            version = self.datasets.get_version(identity, dataset_id, version_id)
        except DatasetError as exc:
            raise RunDatasetUnavailable(str(exc)) from exc
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            rows = self._fetchall(
                connection,
                """
                SELECT sample_id, seq, input, expected_output, context,
                       additional_metadata, warnings, content_hash
                FROM eval_dataset_sample
                WHERE version_id = %s AND dataset_id = %s AND workspace_id = %s
                ORDER BY seq ASC
                """,
                (version_id, dataset_id, identity.workspace_id),
            )
        if not rows:
            raise InvalidRun("dataset version has no samples")
        samples = []
        for row in rows:
            sample = dict(row)
            sample["context"] = _load(row["context"])
            sample["additional_metadata"] = _load(row["additional_metadata"], {})
            sample["warnings"] = _load(row["warnings"], [])
            samples.append(sample)
        return version, samples

    def _judge_snapshot(self, workspace_id: str,
                        judge_model_id: str | None) -> dict[str, Any] | None:
        if not judge_model_id:
            return None
        with self._db().connection() as connection:
            row = self._fetchone(
                connection,
                "SELECT id, name, provider, base_url, model_name, params, enabled "
                "FROM eval_judge_model WHERE workspace_id = %s AND id = %s LIMIT 1",
                (workspace_id, judge_model_id),
            )
        if row is None:
            raise InvalidRun("judge_model_id not found in workspace")
        if not bool(row["enabled"]):
            raise InvalidRun("judge model is disabled")
        return {
            "judge_model_id": str(row["id"]),
            "name": row["name"],
            "provider": row["provider"],
            "base_url": row["base_url"],
            "model_name": row["model_name"],
            "params": _load(row["params"], {}),
            "credential_included": False,
        }

    def _chat_view(self, chat: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        prompt_config = chat.get("prompt_config")
        if not isinstance(prompt_config, dict):
            prompt_config = {}
        prompt = prompt_config.get("system")
        if not isinstance(prompt, str) or not prompt.strip():
            prompt = None
        unavailable = []
        view: dict[str, Any] = {
            "chat_id": chat.get("id") or chat.get("chat_id"),
            "assistant_name": chat.get("name"),
            "prompt_hash": None,
            "prompt_ciphertext": None,
            "prompt_key_id": None,
            "model": {key: chat.get(key) for key in ("llm_id", "prompt_type", "language")
                      if chat.get(key) is not None},
            "generation": prompt_config.get("parameters")
            if isinstance(prompt_config.get("parameters"), dict) else {},
            "retrieval": {key: chat.get(key) for key in (
                "top_k", "top_n", "similarity_threshold", "vector_similarity_weight",
                "rerank_id", "do_refer", "keyword",
            ) if chat.get(key) is not None},
        }
        if prompt:
            view["prompt_hash"] = _hash(prompt)
            ciphertext, key_id, _ = encrypt_credential(self.settings, prompt)
            view["prompt_ciphertext"] = ciphertext
            view["prompt_key_id"] = key_id
        else:
            unavailable.append("chat.prompt")
        if not view["model"].get("llm_id"):
            unavailable.append("chat.model")
        if not view["retrieval"]:
            unavailable.append("chat.retrieval")
        return view, unavailable

    @staticmethod
    def _kb_view(chat: dict[str, Any],
                 kbs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
        dataset_ids = set(chat.get("dataset_ids") or [])
        items = []
        for kb in kbs:
            kb_id = kb.get("kb_id") or kb.get("id")
            if dataset_ids and kb_id not in dataset_ids:
                continue
            items.append({
                "kb_id": kb_id, "name": kb.get("name"),
                "document_count": kb.get("document_count"),
                "chunk_count": kb.get("chunk_count"),
                "index_version": "unavailable",
            })
        return items, ["kbs.index_version"] if items else []

    def _build_snapshot(self, identity: Identity, target: Target, chat: dict[str, Any],
                        kbs: list[dict[str, Any]], version: Any, names: list[str],
                        judge: dict[str, Any] | None) -> TargetSnapshot:
        view, unavailable = self._chat_view(chat)
        kb_items, kb_unavailable = self._kb_view(chat, kbs)
        unavailable.extend(kb_unavailable)
        if not target.build_version and not target.git_commit:
            unavailable.append("target.build_version")
        config_payload = {
            "target": {
                "target_id": target.target_id, "base_url": _display_url(target.base_url),
                "adapter_name": target.adapter_name,
                "contract_version": target.contract_version,
                "build_version": target.build_version, "git_commit": target.git_commit,
            },
            "chat": {"chat_id": view["chat_id"],
                     "assistant_name": view["assistant_name"],
                     "model": view["model"], "generation": view["generation"],
                     "retrieval": view["retrieval"]},
            "kbs": kb_items,
            "dataset": {"dataset_id": version.dataset_id,
                        "version_id": version.version_id,
                        "dataset_hash": version.dataset_hash},
            "metrics": rule_versions(names),
        }
        return TargetSnapshot(
            snapshot_id=uuid.uuid4().hex, run_id="",
            workspace_id=identity.workspace_id,
            target_id=target.target_id, target_name=target.name,
            base_url_display=_display_url(target.base_url),
            product_version=target.product_version, build_version=target.build_version,
            git_commit=target.git_commit, api_contract_version=target.contract_version,
            capabilities=target.capabilities, chat_id=view["chat_id"],
            assistant_name=view["assistant_name"],
            prompt_ciphertext=view["prompt_ciphertext"],
            prompt_key_id=view["prompt_key_id"], prompt_hash=view["prompt_hash"],
            model=view["model"] or None, generation=view["generation"] or None,
            retrieval=view["retrieval"] or None, kbs=kb_items or None,
            config_hash=_hash(config_payload), dataset_hash=version.dataset_hash,
            metric_rule_versions=rule_versions(names), judge_snapshot=judge,
            platform_version="0.1.0",
            snapshot_status="partial" if unavailable else "complete",
            unavailable_fields=unavailable, snapshot_origin="live", captured_at=_now(),
        )

    def _persist_run(self, identity: Identity, payload: Any, target: Target,
                     version: Any, samples: list[dict[str, Any]],
                     snapshot: TargetSnapshot, names: list[str], ip: str | None,
                     user_agent: str | None) -> RunRecord:
        run_id = uuid.uuid4().hex
        snapshot = replace(snapshot, run_id=run_id)
        now = _now()
        status = "queued" if payload.dispatch else "pending"
        dispatch = None
        if payload.dispatch:
            dispatch = _json({"mode": "api_background", "requested_at": now.isoformat()})
        extra = {}
        if payload.timeout_ms is not None:
            extra["timeout_ms"] = payload.timeout_ms
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._workspace(connection, identity.workspace_id)
                self._insert_run(
                    connection, run_id, identity, payload, target, version, samples,
                    snapshot, names, status, dispatch, extra, now,
                )
                self._insert_snapshot(connection, run_id, identity, snapshot)
                batch_ids = self._insert_cases(
                    connection, run_id, identity, target, samples, payload.batch_size, now
                )
                self._insert_batches(connection, run_id, identity, batch_ids, now)
                self._audit(connection, identity, "run.create", run_id, target.target_id,
                            {"case_count": len(samples), "status": status}, now,
                            ip, user_agent)
                connection.commit()
                row = self._fetchone(
                    connection, f"SELECT {RUN_COLUMNS} FROM eval_run r "
                    "WHERE r.id = %s AND r.workspace_id = %s",
                    (run_id, identity.workspace_id),
                )
                return _run_from_row(row)
            except Exception:
                connection.rollback()
                raise

    def _insert_run(self, connection, run_id: str, identity: Identity, payload: Any,
                    target: Target, version: Any, samples: list[dict[str, Any]],
                    snapshot: TargetSnapshot, names: list[str], status: str,
                    dispatch: str | None, extra: dict[str, Any], now: datetime) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO eval_run
                    (id, workspace_id, target_id, target_snapshot_id, dataset_id,
                     version_id, chat_id, adapter_name, contract_version,
                     judge_model_id, metric_names, metric_rule_versions, status,
                     case_count, batch_size, total_cases, pending_cases, dispatch,
                     extra, created_by, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    run_id, identity.workspace_id, target.target_id, snapshot.snapshot_id,
                    version.dataset_id, version.version_id, payload.chat_id,
                    target.adapter_name or LEGACY_ADAPTER, target.contract_version,
                    payload.judge_model_id, _json(names),
                    _json(rule_versions(names)), status, len(samples),
                    payload.batch_size, len(samples), len(samples), dispatch,
                    _json(extra), identity.user_id, now, now,
                ),
            )

    @staticmethod
    def _insert_snapshot(connection, run_id: str, identity: Identity,
                         snapshot: TargetSnapshot) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO eval_target_snapshot
                    (id, run_id, workspace_id, target_id, target_name,
                     base_url_display, product_version, build_version, git_commit,
                     api_contract_version, capabilities_json, chat_id,
                     assistant_name, prompt_ciphertext, prompt_key_id, prompt_hash,
                     model_json, generation_json, retrieval_json, kbs_json,
                     config_hash, dataset_hash, metric_rule_versions, judge_snapshot,
                     platform_version, snapshot_status, unavailable_fields,
                     snapshot_origin, captured_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s)
                """,
                (
                    snapshot.snapshot_id, run_id, identity.workspace_id,
                    snapshot.target_id, snapshot.target_name,
                    snapshot.base_url_display, snapshot.product_version,
                    snapshot.build_version, snapshot.git_commit,
                    snapshot.api_contract_version, _json(snapshot.capabilities),
                    snapshot.chat_id, snapshot.assistant_name,
                    snapshot.prompt_ciphertext, snapshot.prompt_key_id,
                    snapshot.prompt_hash, _json(snapshot.model),
                    _json(snapshot.generation), _json(snapshot.retrieval),
                    _json(snapshot.kbs), snapshot.config_hash, snapshot.dataset_hash,
                    _json(snapshot.metric_rule_versions), _json(snapshot.judge_snapshot),
                    snapshot.platform_version, snapshot.snapshot_status,
                    _json(snapshot.unavailable_fields), snapshot.snapshot_origin,
                    snapshot.captured_at,
                ),
            )

    def _insert_cases(self, connection, run_id: str, identity: Identity,
                      target: Target, samples: list[dict[str, Any]], batch_size: int,
                      now: datetime) -> dict[int, list[str]]:
        batches: dict[int, list[str]] = {}
        with connection.cursor() as cursor:
            for index, sample in enumerate(samples):
                case_id = str(sample["sample_id"])
                batch_no = index // batch_size
                cursor.execute(
                    """
                    INSERT INTO eval_case_result
                        (id, run_id, workspace_id, target_id, case_id, question,
                         expected_output, golden_context, execution_status,
                         case_status, batch_no, extra, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending', 'pending',
                            %s, %s, %s, %s)
                    """,
                    (
                        uuid.uuid4().hex, run_id, identity.workspace_id,
                        target.target_id, case_id, sample["input"],
                        sample["expected_output"], _json(sample["context"]),
                        batch_no, _json({
                            "sample_seq": sample.get("seq"),
                            "content_hash": sample.get("content_hash"),
                            "additional_metadata": sample.get("additional_metadata"),
                            "warnings": sample.get("warnings"),
                        }), now, now,
                    ),
                )
                batches.setdefault(batch_no, []).append(case_id)
        return batches

    @staticmethod
    def _insert_batches(connection, run_id: str, identity: Identity,
                        batches: dict[int, list[str]], now: datetime) -> None:
        with connection.cursor() as cursor:
            for batch_no, case_ids in sorted(batches.items()):
                cursor.execute(
                    """
                    INSERT INTO eval_run_batch
                        (id, run_id, workspace_id, batch_no, case_ids, status,
                         attempt, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, 'pending', 0, %s, %s)
                    """,
                    (uuid.uuid4().hex, run_id, identity.workspace_id, batch_no,
                     _json(case_ids), now, now),
                )

    @staticmethod
    def _select_run(connection, run_id: str, workspace_id: str, lock: bool = False) -> RunRecord:
        suffix = " FOR UPDATE" if lock else ""
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT {RUN_COLUMNS} FROM eval_run r WHERE r.id = %s "
                "AND r.workspace_id = %s" + suffix,
                (run_id, workspace_id),
            )
            if cursor.description is None:
                raise RunNotFound()
            columns = [description[0] for description in cursor.description]
            row = cursor.fetchone()
        if row is None:
            raise RunNotFound()
        return _run_from_row(dict(zip(columns, row)))

    @staticmethod
    def _counts(connection, run_id: str) -> dict[str, int]:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) AS total,
                       COALESCE(SUM(execution_status = 'pending'), 0) AS pending,
                       COALESCE(SUM(execution_status = 'running'), 0) AS running,
                       COALESCE(SUM(execution_status = 'completed'), 0) AS completed,
                       COALESCE(SUM(execution_status = 'failed'), 0) AS failed,
                       COALESCE(SUM(execution_status = 'canceled'), 0) AS canceled
                FROM eval_case_result WHERE run_id = %s
                """,
                (run_id,),
            )
            row = cursor.fetchone()
        return {
            "total": int(row[0]), "pending": int(row[1]), "running": int(row[2]),
            "completed": int(row[3]), "failed": int(row[4]),
            "canceled": int(row[5]),
        }

    @staticmethod
    def _running_counts(connection, run_ids: list[str]) -> dict[str, int]:
        if not run_ids:
            return {}
        placeholders = ",".join(["%s"] * len(run_ids))
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT run_id, COUNT(*) FROM eval_case_result "
                f"WHERE run_id IN ({placeholders}) AND execution_status = 'running' "
                "GROUP BY run_id",
                tuple(run_ids),
            )
            return {str(row[0]): int(row[1]) for row in cursor.fetchall()}

    def running_counts(self, run_ids: list[str]) -> dict[str, int]:
        with self._db().connection() as connection:
            return self._running_counts(connection, run_ids)

    def list_runs(self, identity: Identity, page: int, page_size: int,
                  status: str | None = None, dataset_id: str | None = None,
                  target_id: str | None = None) -> RunPage:
        conditions = ["r.workspace_id = %s"]
        params: list[Any] = [identity.workspace_id]
        if status:
            conditions.append("r.status = %s")
            params.append(status)
        if dataset_id:
            conditions.append("r.dataset_id = %s")
            params.append(dataset_id)
        if target_id:
            conditions.append("r.target_id = %s")
            params.append(target_id)
        where = " AND ".join(conditions)
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            total = self._fetchone(
                connection, f"SELECT COUNT(*) AS total FROM eval_run r WHERE {where}",
                tuple(params),
            )["total"]
            rows = self._fetchall(
                connection,
                f"SELECT {RUN_COLUMNS} FROM eval_run r WHERE {where} "
                "ORDER BY r.created_at DESC LIMIT %s OFFSET %s",
                tuple(params + [page_size, (page - 1) * page_size]),
            )
            running = self._running_counts(connection, [str(row["id"]) for row in rows])
        items = [_run_from_row(row) for row in rows]
        total = int(total)
        return RunPage(items=items, page=page, page_size=page_size, total=total,
                       pages=(total + page_size - 1) // page_size)

    def get_run(self, identity: Identity, run_id: str
                ) -> tuple[RunRecord, TargetSnapshot | None, list[BatchRecord], int]:
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            run = self._select_run(connection, run_id, identity.workspace_id)
            snapshot_row = self._fetchone(
                connection,
                f"SELECT {SNAPSHOT_COLUMNS} FROM eval_target_snapshot "
                "WHERE run_id = %s AND workspace_id = %s LIMIT 1",
                (run_id, identity.workspace_id),
            )
            batch_rows = self._fetchall(
                connection,
                f"SELECT {BATCH_COLUMNS} FROM eval_run_batch WHERE run_id = %s "
                "AND workspace_id = %s ORDER BY batch_no ASC",
                (run_id, identity.workspace_id),
            )
            running = self._running_counts(connection, [run_id]).get(run_id, 0)
        snapshot = _snapshot_from_row(snapshot_row) if snapshot_row else None
        return run, snapshot, [_batch_from_row(row) for row in batch_rows], running

    def get_progress(self, identity: Identity, run_id: str) -> RunProgress:
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            run = self._select_run(connection, run_id, identity.workspace_id)
            counts = self._counts(connection, run_id)
        finished = counts["completed"] + counts["failed"] + counts["canceled"]
        progress = finished / counts["total"] if counts["total"] else 0.0
        end = run.finished_at or _now()
        start = run.started_at
        duration = int((end - start).total_seconds() * 1000) if start else None
        return RunProgress(
            total_cases=counts["total"], pending_cases=counts["pending"],
            running_cases=counts["running"], completed_cases=counts["completed"],
            failed_cases=counts["failed"], finished_cases=finished,
            progress=round(progress, 4), status=run.status,
            started_at=run.started_at, finished_at=run.finished_at,
            duration_ms=duration,
        )

    def list_batches(self, identity: Identity, run_id: str) -> list[BatchRecord]:
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            self._select_run(connection, run_id, identity.workspace_id)
            rows = self._fetchall(
                connection,
                f"SELECT {BATCH_COLUMNS} FROM eval_run_batch WHERE run_id = %s "
                "AND workspace_id = %s ORDER BY batch_no ASC",
                (run_id, identity.workspace_id),
            )
        return [_batch_from_row(row) for row in rows]

    def list_cases(self, identity: Identity, run_id: str, page: int, page_size: int,
                   status: str | None = None) -> CasePage:
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            self._select_run(connection, run_id, identity.workspace_id)
            conditions = ["run_id = %s", "workspace_id = %s"]
            params: list[Any] = [run_id, identity.workspace_id]
            if status:
                conditions.append("case_status = %s")
                params.append(status)
            where = " AND ".join(conditions)
            total = self._fetchone(
                connection,
                f"SELECT COUNT(*) AS total FROM eval_case_result WHERE {where}",
                tuple(params),
            )["total"]
            rows = self._fetchall(
                connection,
                f"SELECT {CASE_COLUMNS} FROM eval_case_result WHERE {where} "
                "ORDER BY batch_no ASC, created_at ASC, id ASC LIMIT %s OFFSET %s",
                tuple(params + [page_size, (page - 1) * page_size]),
            )
        total = int(total)
        return CasePage(
            items=[_case_from_row(row) for row in rows], page=page,
            page_size=page_size, total=total,
            pages=(total + page_size - 1) // page_size,
        )

    def get_case(self, identity: Identity, run_id: str, case_id: str) -> CaseRecord:
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            self._select_run(connection, run_id, identity.workspace_id)
            row = self._fetchone(
                connection,
                f"SELECT {CASE_COLUMNS} FROM eval_case_result "
                "WHERE run_id = %s AND case_id = %s AND workspace_id = %s LIMIT 1",
                (run_id, case_id, identity.workspace_id),
            )
        if row is None:
            raise CaseNotFound()
        return _case_from_row(row)

    def cancel_run(self, identity: Identity, run_id: str, ip: str | None = None,
                   user_agent: str | None = None) -> RunRecord:
        now = _now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._workspace(connection, identity.workspace_id)
                run = self._select_run(connection, run_id, identity.workspace_id, lock=True)
                if run.status in TERMINAL_RUN:
                    raise RunConflict("run is already terminal")
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE eval_case_result SET execution_status = 'canceled', "
                        "case_status = 'canceled', finished_at = %s, updated_at = %s "
                        "WHERE run_id = %s AND case_status = 'pending'",
                        (now, now, run_id),
                    )
                    cursor.execute(
                        "UPDATE eval_run_batch SET status = 'canceled', finished_at = %s, "
                        "updated_at = %s WHERE run_id = %s AND status = 'pending'",
                        (now, now, run_id),
                    )
                    if run.status in ("pending", "queued"):
                        cursor.execute(
                            "UPDATE eval_run SET status = 'canceled', finished_at = %s, "
                            "cancel_requested_at = %s, error = 'canceled', updated_at = %s "
                            "WHERE id = %s AND workspace_id = %s",
                            (now, now, now, run_id, identity.workspace_id),
                        )
                    else:
                        cursor.execute(
                            "UPDATE eval_run SET status = 'cancel_requested', "
                            "cancel_requested_at = %s, updated_at = %s "
                            "WHERE id = %s AND workspace_id = %s",
                            (now, now, run_id, identity.workspace_id),
                        )
                self._refresh_counts(connection, run_id, identity.workspace_id)
                self._audit(connection, identity, "run.cancel", run_id, run.target_id,
                            {"previous_status": run.status}, now, ip, user_agent)
                connection.commit()
                return self._select_run(connection, run_id, identity.workspace_id)
            except Exception:
                connection.rollback()
                raise

    def dispatch_run(self, identity: Identity, run_id: str, ip: str | None = None,
                     user_agent: str | None = None) -> RunRecord:
        now = _now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._workspace(connection, identity.workspace_id)
                run = self._select_run(connection, run_id, identity.workspace_id, lock=True)
                if run.status != "pending" or run.extra.get("dispatched"):
                    raise RunConflict("run is not dispatchable")
                extra = dict(run.extra or {})
                extra["dispatched"] = True
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE eval_run SET status = 'queued', dispatch = %s, extra = %s, "
                        "updated_at = %s WHERE id = %s AND workspace_id = %s",
                        (_json({"mode": "api_background", "requested_at": now.isoformat()}),
                         _json(extra), now, run_id, identity.workspace_id),
                    )
                self._audit(connection, identity, "run.dispatch", run_id, run.target_id,
                            {"previous_status": run.status}, now, ip, user_agent)
                connection.commit()
                return self._select_run(connection, run_id, identity.workspace_id)
            except Exception:
                connection.rollback()
                raise

    def _refresh_counts(self, connection, run_id: str, workspace_id: str,
                        final: bool = False) -> RunRecord:
        run = self._select_run(connection, run_id, workspace_id)
        counts = self._counts(connection, run_id)
        finished = counts["completed"] + counts["failed"] + counts["canceled"]
        progress = finished / counts["total"] if counts["total"] else 0.0
        if final and run.cancel_requested_at:
            status = "canceled"
            finished_at = run.finished_at or _now()
        elif final and finished == counts["total"] and counts["total"] > 0:
            status = "completed" if counts["failed"] == 0 else (
                "failed" if counts["completed"] == 0 else "partial"
            )
            finished_at = run.finished_at or _now()
        else:
            if run.status == "canceled":
                status = "canceled"
            elif run.cancel_requested_at:
                status = "cancel_requested"
            else:
                status = "running"
            finished_at = run.finished_at
        error = run.error
        if final and counts["failed"]:
            error = f"execution failed for {counts['failed']} case(s)"
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE eval_run SET status = %s, total_cases = %s,
                    pending_cases = %s, finished_cases = %s, successful_cases = %s,
                    failed_cases = %s, completed_count = %s,
                    execution_failed_count = %s, progress = %s,
                    finished_at = %s, error = %s, updated_at = %s
                WHERE id = %s AND workspace_id = %s
                """,
                (
                    status, counts["total"], counts["pending"], finished,
                    counts["completed"], counts["failed"], counts["completed"],
                    counts["failed"], round(progress, 4), finished_at, error, _now(),
                    run_id, workspace_id,
                ),
            )
        return self._select_run(connection, run_id, workspace_id)

    def refresh_run(self, workspace_id: str, run_id: str) -> RunRecord:
        with self._db().connection() as connection:
            connection.begin()
            try:
                run = self._refresh_counts(connection, run_id, workspace_id)
                connection.commit()
                return run
            except Exception:
                connection.rollback()
                raise

    def mark_running(self, workspace_id: str, run_id: str) -> None:
        now = _now()
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE eval_run SET status = 'running', "
                    "started_at = COALESCE(started_at, %s), worker_id = 'api-inline', "
                    "updated_at = %s WHERE id = %s AND workspace_id = %s "
                    "AND status IN ('queued', 'pending', 'running')",
                    (now, now, run_id, workspace_id),
                )
            connection.commit()

    def mark_batch_running(self, workspace_id: str, batch_id: str) -> None:
        now = _now()
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE eval_run_batch SET status = 'running', attempt = attempt + 1, "
                    "dispatched_at = COALESCE(dispatched_at, %s), updated_at = %s "
                    "WHERE id = %s AND workspace_id = %s",
                    (now, now, batch_id, workspace_id),
                )
            connection.commit()

    def start_case(self, workspace_id: str, run_id: str, case_id: str) -> None:
        now = _now()
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE eval_case_result SET execution_status = 'running', "
                    "case_status = 'running', attempt = attempt + 1, updated_at = %s "
                    "WHERE run_id = %s AND case_id = %s AND workspace_id = %s "
                    "AND execution_status IN ('pending', 'running')",
                    (now, run_id, case_id, workspace_id),
                )
            connection.commit()

    def complete_case(self, workspace_id: str, case: CaseRecord, result: Any,
                      config_hash: str | None) -> None:
        now = _now()
        chunks = list(result.reference_chunks)
        contents = [str(item.get("content") or "") for item in chunks]
        extra = dict(case.extra or {})
        extra.update({
            "retrieval_rankings": result.retrieval_rankings,
            "context_scope": result.context_scope,
            "token_usage": result.token_usage,
            "capabilities_used": result.capabilities_used,
            "target_version": result.target_version,
        })
        execution_hash = hashlib.sha256(
            f"{case.run_id}:{case.case_id}:{config_hash}:{case.question}".encode("utf-8")
        ).hexdigest()
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE eval_case_result SET actual_output = %s,
                        retrieval_context = %s, evidence_knowledge = %s,
                        evidence_chunks = %s, execution_status = 'completed',
                        case_status = 'completed', failure_kind = NULL,
                        execution_hash = %s, target_request_id = %s,
                        target_http_status = 200, target_trace_id = %s,
                        latency_ms = %s, error_message = NULL, extra = %s,
                        finished_at = %s, updated_at = %s
                    WHERE run_id = %s AND case_id = %s AND workspace_id = %s
                    """,
                    (
                        result.answer, _json(contents), result.knowledge,
                        _json(chunks), execution_hash, result.request_id,
                        result.trace_id, int(result.latency_ms), _json(extra),
                        now, now, case.run_id, case.case_id, workspace_id,
                    ),
                )
            connection.commit()
        self.refresh_run(workspace_id, case.run_id)

    def fail_case(self, workspace_id: str, case: CaseRecord, error: str,
                  failure_kind: str, latency_ms: int,
                  http_status: int | None = None) -> None:
        now = _now()
        extra = dict(case.extra or {})
        extra.update({"execution_error": error[:1000]})
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE eval_case_result SET execution_status = 'failed',
                        case_status = 'failed', failure_kind = %s,
                        target_http_status = %s, latency_ms = %s,
                        error_message = %s, extra = %s, finished_at = %s,
                        updated_at = %s
                    WHERE run_id = %s AND case_id = %s AND workspace_id = %s
                    """,
                    (
                        failure_kind, http_status, int(latency_ms), error[:8000],
                        _json(extra), now, now, case.run_id, case.case_id, workspace_id,
                    ),
                )
            connection.commit()
        self.refresh_run(workspace_id, case.run_id)

    def finish_batch(self, workspace_id: str, batch: BatchRecord) -> None:
        with self._db().connection() as connection:
            rows = self._fetchall(
                connection,
                "SELECT case_status FROM eval_case_result WHERE run_id = %s "
                "AND workspace_id = %s AND batch_no = %s",
                (batch.run_id, workspace_id, batch.batch_no),
            )
            statuses = [str(row["case_status"]) for row in rows]
            if not statuses:
                status = "failed"
            elif all(value in SUCCESS for value in statuses):
                status = "completed"
            elif all(value == "failed" for value in statuses):
                status = "failed"
            elif all(value == "canceled" for value in statuses):
                status = "canceled"
            else:
                status = "partial"
            now = _now()
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE eval_run_batch SET status = %s, finished_at = %s, "
                    "updated_at = %s WHERE id = %s AND workspace_id = %s",
                    (status, now, now, batch.batch_id, workspace_id),
                )
            connection.commit()

    def finalize_run(self, workspace_id: str, run_id: str) -> RunRecord:
        with self._db().connection() as connection:
            connection.begin()
            try:
                run = self._refresh_counts(connection, run_id, workspace_id, final=True)
                connection.commit()
                return run
            except Exception:
                connection.rollback()
                raise
