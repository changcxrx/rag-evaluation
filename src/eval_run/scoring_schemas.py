"""Request/response models for P3.2 scoring and the worker API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class MetricResultInput(BaseModel):
    metric_name: str = Field(min_length=1, max_length=64)
    status: str = Field(default="completed", min_length=1, max_length=32)
    score: float | None = Field(default=None, ge=0, le=1)
    threshold: float | None = Field(default=None, ge=0, le=1)
    passed: bool | None = None
    reason: str = Field(default="", max_length=20000)
    error_message: str = Field(default="", max_length=8000)
    rule_version: str | None = Field(default=None, max_length=32)
    judge_model: str | None = Field(default=None, max_length=128)
    extra: dict[str, Any] = Field(default_factory=dict)


class CaseResultInput(BaseModel):
    case_id: str = Field(min_length=1, max_length=255)
    metrics: list[MetricResultInput] = Field(min_length=1, max_length=32)


class ResultsRequest(BaseModel):
    worker_id: str | None = Field(default=None, max_length=128)
    cases: list[CaseResultInput] = Field(min_length=1, max_length=200)


class WorkerRunRequest(BaseModel):
    worker_id: str | None = Field(default=None, max_length=128)


class BatchStatusRequest(WorkerRunRequest):
    status: str = Field(min_length=1, max_length=24)
    error: str | None = Field(default=None, max_length=8000)


class JudgeRequest(BaseModel):
    judge_model_id: str = Field(min_length=32, max_length=32)
    prompt: str = Field(min_length=1, max_length=200000)
    json_schema: dict[str, Any] | None = None
    temperature: float = Field(default=0.0, ge=0, le=2)


class JudgeResponse(BaseModel):
    content: str
    model: str
    usage: dict[str, int] = Field(default_factory=dict)


class ScoringStatusResponse(BaseModel):
    run_id: str
    status: str
    scoring_status: str
    metric_count: int
    total_cases: int
    expected_results: int
    result_count: int
    completed: int
    not_applicable: int
    scoring_failed: int
    execution_failed: int
    cancel_requested: bool


class MetricSummaryItem(BaseModel):
    metric_name: str
    metric_group: str
    rule_version: str
    total: int
    scored: int
    avg_score: float | None
    passed: int
    pass_rate: float | None
    not_applicable: int
    scoring_failed: int
    execution_failed: int


class MetricSummaryResponse(BaseModel):
    run_id: str
    status: str
    scoring_status: str
    metric_count: int
    total_cases: int
    scored_results: int
    overall_avg_score: float | None
    items: list[MetricSummaryItem]


class MetricResultResponse(BaseModel):
    result_id: str
    run_id: str
    case_id: str
    metric_name: str
    metric_group: str
    score: float | None
    threshold: float | None
    passed: bool | None
    reason: str
    status: str
    judge_model: str | None
    rule_version: str | None
    context_source: str | None
    error_message: str
    token_usage: dict[str, Any] | None
    prompt_hash: str | None
    extra: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class MetricResultListResponse(BaseModel):
    items: list[MetricResultResponse]
    page: int
    page_size: int
    total: int
    pages: int


class CaseMetricResponse(BaseModel):
    run_id: str
    case_id: str
    question: str
    items: list[MetricResultResponse]


class MetricCaseItem(MetricResultResponse):
    question: str


class MetricCaseListResponse(BaseModel):
    run_id: str
    metric_name: str
    items: list[MetricCaseItem]
    page: int
    page_size: int
    total: int
    pages: int
