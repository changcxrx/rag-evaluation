"""Pydantic contracts for dataset management and imports."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator, model_validator

from .service import (
    Dataset,
    DatasetSample,
    DatasetVersion,
    SamplePage,
    VersionPage,
)


def _iso_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


class DatasetResponse(BaseModel):
    dataset_id: str
    name: str
    description: str | None
    latest_version_no: int
    version_count: int
    sample_count: int
    latest_version_id: str | None
    dataset_hash: str | None
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_datetime(self, value: datetime) -> str:
        return _iso_utc(value)

    @classmethod
    def from_record(cls, dataset: Dataset) -> "DatasetResponse":
        return cls(
            dataset_id=dataset.dataset_id,
            name=dataset.name,
            description=dataset.description,
            latest_version_no=dataset.latest_version_no,
            version_count=dataset.version_count,
            sample_count=dataset.sample_count,
            latest_version_id=dataset.latest_version_id,
            dataset_hash=dataset.dataset_hash,
            created_at=dataset.created_at,
            updated_at=dataset.updated_at,
        )


class DatasetListResponse(BaseModel):
    items: list[DatasetResponse]
    page: int
    page_size: int
    total: int
    pages: int


class DatasetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value


class DatasetUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value

    @model_validator(mode="after")
    def require_one_field(self) -> "DatasetUpdateRequest":
        if self.name is None and "description" not in self.model_fields_set:
            raise ValueError("at least one mutable field is required")
        return self


class DatasetVersionResponse(BaseModel):
    version_id: str
    dataset_id: str
    version_no: int
    file_name: str
    file_format: str
    file_hash: str
    file_size: int
    dataset_hash: str | None
    total_rows: int
    valid_rows: int
    invalid_rows: int
    warning_count: int
    import_status: str
    comment: str | None
    created_at: datetime

    @field_serializer("created_at")
    def serialize_datetime(self, value: datetime) -> str:
        return _iso_utc(value)

    @classmethod
    def from_record(cls, version: DatasetVersion) -> "DatasetVersionResponse":
        return cls(
            version_id=version.version_id,
            dataset_id=version.dataset_id,
            version_no=version.version_no,
            file_name=version.file_name,
            file_format=version.file_format,
            file_hash=version.file_hash,
            file_size=version.file_size,
            dataset_hash=version.dataset_hash,
            total_rows=version.total_rows,
            valid_rows=version.valid_rows,
            invalid_rows=version.invalid_rows,
            warning_count=version.warning_count,
            import_status=version.import_status,
            comment=version.comment,
            created_at=version.created_at,
        )


class VersionListResponse(BaseModel):
    items: list[DatasetVersionResponse]
    page: int
    page_size: int
    total: int
    pages: int

    @classmethod
    def from_page(cls, page: VersionPage) -> "VersionListResponse":
        return cls(
            items=[DatasetVersionResponse.from_record(item) for item in page.items],
            page=page.page,
            page_size=page.page_size,
            total=page.total,
            pages=page.pages,
        )


class DatasetSampleResponse(BaseModel):
    sample_id: str
    seq: int
    input: str
    expected_output: str | None
    context: list[Any] | None
    additional_metadata: dict[str, Any] | None
    warnings: list[Any] | None
    content_hash: str | None

    @classmethod
    def from_record(cls, sample: DatasetSample) -> "DatasetSampleResponse":
        return cls(
            sample_id=sample.sample_id,
            seq=sample.seq,
            input=sample.input,
            expected_output=sample.expected_output,
            context=sample.context,
            additional_metadata=sample.additional_metadata,
            warnings=sample.warnings,
            content_hash=sample.content_hash,
        )


class SampleListResponse(BaseModel):
    items: list[DatasetSampleResponse]
    page: int
    page_size: int
    total: int
    pages: int

    @classmethod
    def from_page(cls, page: SamplePage) -> "SampleListResponse":
        return cls(
            items=[DatasetSampleResponse.from_record(item) for item in page.items],
            page=page.page,
            page_size=page.page_size,
            total=page.total,
            pages=page.pages,
        )


class DatasetHashResponse(BaseModel):
    dataset_id: str
    latest_version_no: int
    dataset_hash: str | None
