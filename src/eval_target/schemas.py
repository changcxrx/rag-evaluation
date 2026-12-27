"""Pydantic contracts for Target management and debug execution."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_serializer, field_validator, model_validator

from .models import ExecuteResult, ProbeResult, Target


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


class TargetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    base_url: str = Field(min_length=1, max_length=512)
    auth_type: Literal["service_token", "legacy_api_token", "username_password"] = "legacy_api_token"
    token: SecretStr = Field(min_length=1, max_length=4096)
    adapter_name: str | None = Field(default=None, max_length=64)
    verify_tls: bool = True
    timeout_ms: int = Field(default=60000, ge=1000, le=120000)
    max_concurrency: int = Field(default=4, ge=1, le=64)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value


class TargetUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    auth_type: Literal["service_token", "legacy_api_token", "username_password"] | None = None
    adapter_name: str | None = Field(default=None, max_length=64)
    enabled: bool | None = None
    verify_tls: bool | None = None
    timeout_ms: int | None = Field(default=None, ge=1000, le=120000)
    max_concurrency: int | None = Field(default=None, ge=1, le=64)

    @model_validator(mode="after")
    def require_one_field(self) -> "TargetUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("at least one mutable field is required")
        return self


class CredentialRotateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(min_length=1, max_length=4096)


class TargetResponse(BaseModel):
    target_id: str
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
    created_at: datetime
    updated_at: datetime

    @field_serializer("last_probe_at", "created_at", "updated_at")
    def serialize_datetime(self, value: datetime | None) -> str | None:
        return _iso_utc(value)

    @classmethod
    def from_record(cls, target: Target) -> "TargetResponse":
        return cls(
            target_id=target.target_id,
            name=target.name,
            description=target.description,
            base_url=target.base_url,
            adapter_name=target.adapter_name,
            auth_type=target.auth_type,
            contract_version=target.contract_version,
            enabled=target.enabled,
            verify_tls=target.verify_tls,
            timeout_ms=target.timeout_ms,
            max_concurrency=target.max_concurrency,
            health_status=target.health_status,
            last_probe_at=target.last_probe_at,
            last_probe_error=target.last_probe_error,
            product_version=target.product_version,
            build_version=target.build_version,
            git_commit=target.git_commit,
            capabilities=target.capabilities,
            credential_fingerprint=target.credential_fingerprint,
            created_at=target.created_at,
            updated_at=target.updated_at,
        )


class TargetListResponse(BaseModel):
    items: list[TargetResponse]
    page: int
    page_size: int
    total: int
    pages: int


class ProbeResponse(BaseModel):
    target_id: str
    adapter_name: str
    contract_version: str
    health_status: str
    product_version: str | None
    build_version: str | None
    git_commit: str | None
    capabilities: dict[str, Any]
    error: str | None

    @classmethod
    def from_record(cls, target_id: str, result: ProbeResult) -> "ProbeResponse":
        return cls(
            target_id=target_id,
            adapter_name=result.adapter_name,
            contract_version=result.contract_version,
            health_status=result.health_status,
            product_version=result.product_version,
            build_version=result.build_version,
            git_commit=result.git_commit,
            capabilities=result.capabilities,
            error=result.error,
        )


class CatalogResponse(BaseModel):
    items: list[dict[str, Any]]
    total: int


class TargetExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str | None = Field(default=None, min_length=8, max_length=128)
    chat_id: str = Field(min_length=1, max_length=128)
    question: str = Field(min_length=1, max_length=10000)
    include_evidence: bool = True
    timeout_ms: int | None = Field(default=None, ge=1000, le=120000)

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question must not be blank")
        return value


class TargetExecuteResponse(BaseModel):
    request_id: str
    answer: str
    reference_chunks: list[dict[str, Any]]
    knowledge: str | None
    retrieval_rankings: dict[str, Any] | None
    token_usage: dict[str, Any] | None
    latency_ms: int
    context_scope: str
    target_version: dict[str, Any]
    capabilities_used: list[str]
    trace_id: str | None

    @classmethod
    def from_record(cls, result: ExecuteResult) -> "TargetExecuteResponse":
        return cls(
            request_id=result.request_id,
            answer=result.answer,
            reference_chunks=result.reference_chunks,
            knowledge=result.knowledge,
            retrieval_rankings=result.retrieval_rankings,
            token_usage=result.token_usage,
            latency_ms=result.latency_ms,
            context_scope=result.context_scope,
            target_version=result.target_version,
            capabilities_used=result.capabilities_used,
            trace_id=result.trace_id,
        )
