"""Frozen metric names and rule versions used by run snapshots."""

from __future__ import annotations

from eval_core.metrics import METRIC_GROUPS

from .errors import InvalidRun


def validate_metric_names(names: list[str]) -> list[str]:
    deduplicated: list[str] = []
    for name in names:
        if name not in METRIC_GROUPS:
            raise InvalidRun(f"unknown metric: {name}")
        if name not in deduplicated:
            deduplicated.append(name)
    return deduplicated


def rule_versions(names: list[str]) -> dict[str, str]:
    return {name: METRIC_GROUPS[name][1] for name in names}
