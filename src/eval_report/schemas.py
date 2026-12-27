"""Request contracts for report generation and comparison."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ComparisonCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline_run_id: str = Field(min_length=32, max_length=32)
    candidate_run_id: str = Field(min_length=32, max_length=32)
    comparison_name: str = Field(min_length=1, max_length=255)

    @field_validator("comparison_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("comparison_name must not be blank")
        return value


class ReportQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_cases: bool = True
