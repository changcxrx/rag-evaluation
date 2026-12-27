"""Descriptive statistics and score buckets for evaluation reports."""

from __future__ import annotations

import statistics
from typing import Iterable

BUCKETS = (
    ("0.0-0.2", 0.0, 0.2),
    ("0.2-0.4", 0.2, 0.4),
    ("0.4-0.6", 0.4, 0.6),
    ("0.6-0.8", 0.6, 0.8),
    ("0.8-1.0", 0.8, 1.0000001),
)


def percentile(values: Iterable[float], percent: float) -> float | None:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percent / 100.0
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def describe(values: Iterable[float]) -> dict[str, float | int | None]:
    ordered = [float(value) for value in values]
    if not ordered:
        return {"count": 0, "mean": None, "median": None, "min": None,
                "max": None, "stddev": None}
    return {
        "count": len(ordered),
        "mean": round(statistics.fmean(ordered), 6),
        "median": round(statistics.median(ordered), 6),
        "min": round(min(ordered), 6),
        "max": round(max(ordered), 6),
        "stddev": round(statistics.pstdev(ordered), 6),
    }


def score_distribution(values: Iterable[float]) -> dict[str, object]:
    ordered = [float(value) for value in values]
    items = []
    for label, lower, upper in BUCKETS:
        count = sum(1 for value in ordered if lower <= value < upper)
        items.append({"bucket": label, "lower": lower,
                      "upper": 1.0 if label == "0.8-1.0" else upper,
                      "count": count})
    return {"buckets": items, "raw_scores": [round(value, 6) for value in ordered]}


def latency_summary(values: Iterable[int]) -> dict[str, float | int | None]:
    ordered = [int(value) for value in values if int(value) > 0]
    return {
        "count": len(ordered),
        "avg_ms": round(statistics.fmean(ordered), 2) if ordered else None,
        "p50_ms": round(percentile(ordered, 50), 2) if ordered else None,
        "p95_ms": round(percentile(ordered, 95), 2) if ordered else None,
        "p99_ms": round(percentile(ordered, 99), 2) if ordered else None,
    }
