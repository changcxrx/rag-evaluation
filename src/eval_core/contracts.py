"""Pure-Python metric contracts shared by API and worker."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


COMPLETED = "completed"
NOT_APPLICABLE = "not_applicable"
SCORING_FAILED = "scoring_failed"
EXECUTION_FAILED = "execution_failed"
TERMINAL = frozenset({COMPLETED, NOT_APPLICABLE, SCORING_FAILED, EXECUTION_FAILED})


@dataclass
class ExecutionResult:
    actual_output: str = ""
    retrieval_context: list[str] = field(default_factory=list)
    evidence_knowledge: str = ""
    evidence_chunks: list[dict[str, Any]] = field(default_factory=list)
    retrieval_rankings: dict[str, Any] = field(default_factory=dict)
    token_usage: dict[str, Any] = field(default_factory=dict)
    execution_status: str = "completed"
    failure_kind: str = ""
    error_message: str = ""
    context_scope: str = ""
    latency_ms: int = 0

    @property
    def completed(self) -> bool:
        return self.execution_status == "completed"

    @property
    def has_retrieval_context(self) -> bool:
        return bool(self.retrieval_context) or bool(self.evidence_knowledge)

    @property
    def chunk_ids(self) -> list[str]:
        ids: list[str] = []
        for chunk in self.evidence_chunks:
            value = chunk.get("chunk_id") or chunk.get("id")
            if value:
                ids.append(str(value))
            for source in chunk.get("sources") or []:
                source_id = source.get("chunk_id") or source.get("id")
                if source_id:
                    ids.append(str(source_id))
        return list(dict.fromkeys(ids))


@dataclass
class MetricResult:
    metric_name: str
    metric_group: str = "deepeval"
    score: float | None = None
    threshold: float | None = None
    passed: bool | None = None
    reason: str = ""
    status: str = COMPLETED
    judge_model: str | None = None
    rule_version: str | None = None
    context_source: str | None = None
    error_message: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def not_applicable(cls, name: str, reason: str, *, group: str,
                       version: str, context: str) -> "MetricResult":
        return cls(metric_name=name, metric_group=group, status=NOT_APPLICABLE,
                   reason=reason, rule_version=version, context_source=context)

    @classmethod
    def scoring_failed(cls, name: str, error: str, *, group: str,
                       version: str, context: str,
                       judge_model: str | None = None) -> "MetricResult":
        return cls(metric_name=name, metric_group=group, status=SCORING_FAILED,
                   error_message=error[:8000], rule_version=version,
                   context_source=context, judge_model=judge_model)

    @classmethod
    def execution_failed(cls, name: str, error: str, *, group: str,
                         version: str, context: str) -> "MetricResult":
        return cls(metric_name=name, metric_group=group, status=EXECUTION_FAILED,
                   error_message=error[:8000], rule_version=version,
                   context_source=context)
