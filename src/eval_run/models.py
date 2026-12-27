"""Normalized EvalRun, batch, case and snapshot records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class TargetSnapshot:
    snapshot_id: str
    run_id: str
    workspace_id: str
    target_id: str
    target_name: str
    base_url_display: str
    product_version: str | None
    build_version: str | None
    git_commit: str | None
    api_contract_version: str | None
    capabilities: dict[str, Any] | None
    chat_id: str | None
    assistant_name: str | None
    prompt_ciphertext: str | None
    prompt_key_id: str | None
    prompt_hash: str | None
    model: dict[str, Any] | None
    generation: dict[str, Any] | None
    retrieval: dict[str, Any] | None
    kbs: list[dict[str, Any]] | None
    config_hash: str | None
    dataset_hash: str | None
    metric_rule_versions: dict[str, Any] | None
    judge_snapshot: dict[str, Any] | None
    platform_version: str | None
    snapshot_status: str
    unavailable_fields: list[str]
    snapshot_origin: str
    captured_at: datetime


@dataclass(frozen=True)
class RunRecord:
    run_id: str
    workspace_id: str
    target_id: str
    target_snapshot_id: str | None
    dataset_id: str
    version_id: str
    chat_id: str
    adapter_name: str
    contract_version: str | None
    judge_model_id: str | None
    metric_names: list[str]
    metric_rule_versions: dict[str, Any]
    status: str
    case_count: int
    completed_count: int
    not_applicable_count: int
    scoring_failed_count: int
    execution_failed_count: int
    batch_size: int
    total_cases: int
    finished_cases: int
    successful_cases: int
    failed_cases: int
    pending_cases: int
    progress: float
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None
    worker_id: str | None
    error: str | None
    extra: dict[str, Any] | None
    created_by: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class RunPage:
    items: list[RunRecord]
    page: int
    page_size: int
    total: int
    pages: int


@dataclass(frozen=True)
class BatchRecord:
    batch_id: str
    run_id: str
    workspace_id: str
    batch_no: int
    case_ids: list[str]
    status: str
    attempt: int
    message_id: str | None
    dispatched_at: datetime | None
    finished_at: datetime | None
    error: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CaseRecord:
    case_result_id: str
    run_id: str
    workspace_id: str
    target_id: str
    case_id: str
    question: str
    expected_output: str | None
    actual_output: str | None
    golden_context: Any
    retrieval_context: Any
    evidence_knowledge: str | None
    evidence_chunks: Any
    execution_status: str
    failure_kind: str | None
    case_status: str
    batch_no: int
    attempt: int
    execution_hash: str | None
    target_request_id: str | None
    target_http_status: int | None
    target_trace_id: str | None
    latency_ms: int
    error_message: str | None
    extra: dict[str, Any] | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CasePage:
    items: list[CaseRecord]
    page: int
    page_size: int
    total: int
    pages: int


@dataclass(frozen=True)
class RunProgress:
    total_cases: int
    pending_cases: int
    running_cases: int
    completed_cases: int
    failed_cases: int
    finished_cases: int
    progress: float
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
