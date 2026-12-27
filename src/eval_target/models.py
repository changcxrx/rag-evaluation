"""Normalized Target, catalog and execution records."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class Target:
    target_id: str
    workspace_id: str
    name: str
    description: str | None
    base_url: str
    adapter_name: str | None
    auth_type: str
    contract_version: str | None
    enabled: bool
    verify_tls: bool
    timeout_ms: int
    max_concurrency: int
    health_status: str
    last_probe_at: datetime | None
    last_probe_error: str | None
    product_version: str | None
    build_version: str | None
    git_commit: str | None
    capabilities: dict[str, Any] | None
    credential_fingerprint: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class TargetPage:
    items: list[Target]
    page: int
    page_size: int
    total: int
    pages: int


@dataclass(frozen=True)
class ProbeResult:
    adapter_name: str
    contract_version: str
    health_status: str
    product_version: str | None
    build_version: str | None
    git_commit: str | None
    capabilities: dict[str, Any]
    error: str | None = None


@dataclass(frozen=True)
class ExecuteRequest:
    request_id: str
    chat_id: str
    question: str
    include_evidence: bool = True
    timeout_ms: int | None = None


@dataclass(frozen=True)
class ExecuteResult:
    request_id: str
    answer: str
    reference_chunks: list[dict[str, Any]]
    knowledge: str | None
    retrieval_rankings: dict[str, Any] | None
    token_usage: dict[str, Any] | None
    latency_ms: int
    context_scope: str
    target_version: dict[str, Any] = field(default_factory=dict)
    capabilities_used: list[str] = field(default_factory=list)
    trace_id: str | None = None
