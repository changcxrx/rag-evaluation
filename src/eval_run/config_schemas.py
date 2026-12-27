"""Request/response models for Judge model configuration."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class JudgeParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temperature: float = Field(default=0.0, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=200000)
    timeout: float = Field(default=120.0, ge=1, le=600)


class JudgeModelCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    provider: str = Field(default="openai-compatible", min_length=1, max_length=64)
    base_url: str = Field(min_length=1, max_length=512)
    model_name: str = Field(min_length=1, max_length=128)
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    params: JudgeParams = Field(default_factory=JudgeParams)
    enabled: bool = True

    @field_validator("name", "provider", "model_name")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        parsed = urlparse(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("base_url must be an http(s) URL")
        return cleaned


class JudgeModelUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128)
    provider: str | None = Field(default=None, min_length=1, max_length=64)
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    model_name: str | None = Field(default=None, min_length=1, max_length=128)
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    clear_api_key: bool = False
    params: JudgeParams | None = None
    enabled: bool | None = None

    @field_validator("name", "provider", "model_name")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned

    @field_validator("base_url")
    @classmethod
    def _validate_optional_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().rstrip("/")
        parsed = urlparse(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("base_url must be an http(s) URL")
        return cleaned


class JudgeModelResponse(BaseModel):
    judge_model_id: str
    name: str
    provider: str
    base_url: str
    model_name: str
    enabled: bool
    has_api_key: bool
    params: dict[str, Any]
    created_at: datetime | None = None
    updated_at: datetime | None = None


class JudgeModelListResponse(BaseModel):
    items: list[JudgeModelResponse]
    total: int


class JudgeTestResponse(BaseModel):
    ok: bool
    model: str
    content: str
    usage: dict[str, int] = Field(default_factory=dict)
    latency_ms: int
