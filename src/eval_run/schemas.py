"""Pydantic contracts for EvalRun management and execution results."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator, model_validator

from .models import (
    BatchRecord,
    CaseRecord,
    RunProgress,
    RunRecord,
    TargetSnapshot,
)


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


class RunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str = Field(min_length=32, max_length=32)
    chat_id: str = Field(min_length=1, max_length=128)
    dataset_id: str = Field(min_length=32, max_length=32)
    version_id: str | None = Field(default=None, min_length=32, max_length=32)
    dataset_version_id: str | None = Field(default=None, min_length=32, max_length=32)
    metric_names: list[str] = Field(default_factory=list, max_length=32)
    judge_model_id: str | None = Field(default=None, min_length=32, max_length=32)
    batch_size: int = Field(default=5, ge=1, le=50)
    dispatch: bool = True
    timeout_ms: int | None = Field(default=None, ge=1000, le=120000)

    @model_validator(mode="after")
    def resolve_version(self) -> "RunCreateRequest":
        if (self.version_id is None) == (self.dataset_version_id is None):
            raise ValueError("exactly one of version_id or dataset_version_id is required")
        if self.version_id is None:
            self.version_id = self.dataset_version_id
        return self

    @field_validator("metric_names")
    @classmethod
    def unique_metrics(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class SnapshotResponse(BaseModel):
    snapshot_id: str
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

    @field_serializer("captured_at")
    def serialize_captured_at(self, value: datetime) -> str:
        return _iso_utc(value) or ""

    @classmethod
    def from_record(cls, snapshot: TargetSnapshot) -> "SnapshotResponse":
        return cls(
            snapshot_id=snapshot.snapshot_id,
            target_id=snapshot.target_id,
            target_name=snapshot.target_name,
            base_url_display=snapshot.base_url_display,
            product_version=snapshot.product_version,
            build_version=snapshot.build_version,
            git_commit=snapshot.git_commit,
            api_contract_version=snapshot.api_contract_version,
            capabilities=snapshot.capabilities,
            chat_id=snapshot.chat_id,
            assistant_name=snapshot.assistant_name,
            prompt_hash=snapshot.prompt_hash,
            model=snapshot.model,
            generation=snapshot.generation,
            retrieval=snapshot.retrieval,
            kbs=snapshot.kbs,
            config_hash=snapshot.config_hash,
            dataset_hash=snapshot.dataset_hash,
            metric_rule_versions=snapshot.metric_rule_versions,
            judge_snapshot=snapshot.judge_snapshot,
            platform_version=snapshot.platform_version,
            snapshot_status=snapshot.snapshot_status,
            unavailable_fields=snapshot.unavailable_fields,
            snapshot_origin=snapshot.snapshot_origin,
            captured_at=snapshot.captured_at,
        )


class RunResponse(BaseModel):
    run_id: str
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
    total_cases: int
    pending_cases: int
    running_cases: int
    completed_cases: int
    successful_cases: int
    failed_cases: int
    finished_cases: int
    progress: float
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None
    error: str | None
    created_at: datetime
    updated_at: datetime

    @field_serializer("started_at", "finished_at", "cancel_requested_at",
                      "created_at", "updated_at")
    def serialize_datetime(self, value: datetime | None) -> str | None:
        return _iso_utc(value)

    @classmethod
    def from_record(cls, run: RunRecord, running_cases: int = 0) -> "RunResponse":
        return cls(
            run_id=run.run_id,
            target_id=run.target_id,
            target_snapshot_id=run.target_snapshot_id,
            dataset_id=run.dataset_id,
            version_id=run.version_id,
            chat_id=run.chat_id,
            adapter_name=run.adapter_name,
            contract_version=run.contract_version,
            judge_model_id=run.judge_model_id,
            metric_names=run.metric_names,
            metric_rule_versions=run.metric_rule_versions,
            status=run.status,
            case_count=run.case_count,
            total_cases=run.total_cases,
            pending_cases=run.pending_cases,
            running_cases=running_cases,
            completed_cases=run.successful_cases,
            successful_cases=run.successful_cases,
            failed_cases=run.failed_cases,
            finished_cases=run.finished_cases,
            progress=run.progress,
            started_at=run.started_at,
            finished_at=run.finished_at,
            cancel_requested_at=run.cancel_requested_at,
            error=run.error,
            created_at=run.created_at,
            updated_at=run.updated_at,
        )


class RunDetailResponse(RunResponse):
    snapshot: SnapshotResponse | None = None
    batches: list["BatchResponse"] = Field(default_factory=list)


class RunListResponse(BaseModel):
    items: list[RunResponse]
    page: int
    page_size: int
    total: int
    pages: int


class BatchResponse(BaseModel):
    batch_id: str
    batch_no: int
    case_ids: list[str]
    status: str
    attempt: int
    message_id: str | None
    dispatched_at: datetime | None
    finished_at: datetime | None
    error: str | None

    @field_serializer("dispatched_at", "finished_at")
    def serialize_datetime(self, value: datetime | None) -> str | None:
        return _iso_utc(value)

    @classmethod
    def from_record(cls, batch: BatchRecord) -> "BatchResponse":
        return cls(
            batch_id=batch.batch_id,
            batch_no=batch.batch_no,
            case_ids=batch.case_ids,
            status=batch.status,
            attempt=batch.attempt,
            message_id=batch.message_id,
            dispatched_at=batch.dispatched_at,
            finished_at=batch.finished_at,
            error=batch.error,
        )


class CaseResponse(BaseModel):
    case_id: str
    batch_no: int
    question: str
    expected_output: str | None
    actual_output: str | None
    execution_status: str
    case_status: str
    failure_kind: str | None
    latency_ms: int
    target_request_id: str | None
    target_http_status: int | None
    error_message: str | None
    context_scope: str | None
    chunk_count: int
    finished_at: datetime | None

    @field_serializer("finished_at")
    def serialize_finished_at(self, value: datetime | None) -> str | None:
        return _iso_utc(value)

    @classmethod
    def from_record(cls, case: CaseRecord) -> "CaseResponse":
        extra = case.extra or {}
        chunks = case.evidence_chunks if isinstance(case.evidence_chunks, list) else []
        return cls(
            case_id=case.case_id,
            batch_no=case.batch_no,
            question=case.question,
            expected_output=case.expected_output,
            actual_output=case.actual_output,
            execution_status=case.execution_status,
            case_status=case.case_status,
            failure_kind=case.failure_kind,
            latency_ms=case.latency_ms,
            target_request_id=case.target_request_id,
            target_http_status=case.target_http_status,
            error_message=case.error_message,
            context_scope=extra.get("context_scope"),
            chunk_count=len(chunks),
            finished_at=case.finished_at,
        )


class CaseDetailResponse(CaseResponse):
    golden_context: Any
    retrieval_context: Any
    evidence_knowledge: str | None
    evidence_chunks: Any
    retrieval_rankings: Any
    token_usage: Any
    capabilities_used: list[str]
    target_version: Any
    target_trace_id: str | None
    execution_hash: str | None
    extra: dict[str, Any] | None

    @classmethod
    def from_record(cls, case: CaseRecord) -> "CaseDetailResponse":
        extra = case.extra or {}
        return cls(
            **CaseResponse.from_record(case).model_dump(),
            golden_context=case.golden_context,
            retrieval_context=case.retrieval_context,
            evidence_knowledge=case.evidence_knowledge,
            evidence_chunks=case.evidence_chunks,
            retrieval_rankings=extra.get("retrieval_rankings"),
            token_usage=extra.get("token_usage"),
            capabilities_used=list(extra.get("capabilities_used") or []),
            target_version=extra.get("target_version"),
            target_trace_id=case.target_trace_id,
            execution_hash=case.execution_hash,
            extra=case.extra,
        )


class CaseExecutionResponse(BaseModel):
    case_id: str
    execution_status: str
    failure_kind: str | None
    actual_output: str | None
    retrieval_context: Any
    evidence_knowledge: str | None
    evidence_chunks: Any
    retrieval_rankings: Any
    context_scope: str | None
    token_usage: Any
    capabilities_used: list[str]
    target_version: Any
    latency_ms: int
    target_request_id: str | None
    target_trace_id: str | None
    target_http_status: int | None
    error_message: str | None
    execution_hash: str | None
    finished_at: datetime | None

    @field_serializer("finished_at")
    def serialize_finished_at(self, value: datetime | None) -> str | None:
        return _iso_utc(value)

    @classmethod
    def from_record(cls, case: CaseRecord) -> "CaseExecutionResponse":
        extra = case.extra or {}
        return cls(
            case_id=case.case_id,
            execution_status=case.execution_status,
            failure_kind=case.failure_kind,
            actual_output=case.actual_output,
            retrieval_context=case.retrieval_context,
            evidence_knowledge=case.evidence_knowledge,
            evidence_chunks=case.evidence_chunks,
            retrieval_rankings=extra.get("retrieval_rankings"),
            context_scope=extra.get("context_scope"),
            token_usage=extra.get("token_usage"),
            capabilities_used=list(extra.get("capabilities_used") or []),
            target_version=extra.get("target_version"),
            latency_ms=case.latency_ms,
            target_request_id=case.target_request_id,
            target_trace_id=case.target_trace_id,
            target_http_status=case.target_http_status,
            error_message=case.error_message,
            execution_hash=case.execution_hash,
            finished_at=case.finished_at,
        )


class CaseListResponse(BaseModel):
    items: list[CaseResponse]
    page: int
    page_size: int
    total: int
    pages: int


class RunProgressResponse(BaseModel):
    run_id: str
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

    @field_serializer("started_at", "finished_at")
    def serialize_datetime(self, value: datetime | None) -> str | None:
        return _iso_utc(value)

    @classmethod
    def from_record(cls, run_id: str, progress: RunProgress) -> "RunProgressResponse":
        return cls(run_id=run_id, **progress.__dict__)


class BatchListResponse(BaseModel):
    items: list[BatchResponse]
    total: int
