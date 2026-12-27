"""Frozen metric contracts and scoring primitives for P3.2."""

from .contracts import COMPLETED, EXECUTION_FAILED, NOT_APPLICABLE, SCORING_FAILED, ExecutionResult, MetricResult
from .metrics import METRIC_GROUPS, METRIC_NAMES, METRIC_SPECS, catalog
from .scoring import score_case

__all__ = [
    "COMPLETED", "EXECUTION_FAILED", "NOT_APPLICABLE", "SCORING_FAILED",
    "ExecutionResult", "MetricResult", "METRIC_GROUPS", "METRIC_NAMES",
    "METRIC_SPECS", "catalog", "score_case",
]
