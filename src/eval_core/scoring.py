"""Deterministic + DeepEval scoring for one persisted EvalCase."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .contracts import ExecutionResult, MetricResult
from .deepeval_adapter import empty_answer_score, run_deepeval_results
from .metrics import DEEPEVAL, DOMAIN, METRIC_SPECS, RETRIEVAL, domain_results, retrieval_results


def _unknown(name: str) -> MetricResult:
    return MetricResult.scoring_failed(
        name, f"unsupported metric {name!r}", group="deepeval",
        version="unknown", context="none")


def score_case(sample: Mapping[str, Any], execution: ExecutionResult,
               metric_names: Sequence[str], judge: Any = None) -> list[MetricResult]:
    if not execution.completed:
        return [MetricResult.execution_failed(
            name, execution.error_message or "the RAG execution failed",
            group=METRIC_SPECS[name].group if name in METRIC_SPECS else "deepeval",
            version=METRIC_SPECS[name].rule_version if name in METRIC_SPECS else "unknown",
            context=METRIC_SPECS[name].context_source if name in METRIC_SPECS else "none",
        ) for name in metric_names]

    metadata = sample.get("additional_metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    results: dict[str, MetricResult] = {}
    retrieval_names = [name for name in metric_names
                       if name in METRIC_SPECS and METRIC_SPECS[name].group == RETRIEVAL]
    domain_names = [name for name in metric_names
                    if name in METRIC_SPECS and METRIC_SPECS[name].group == DOMAIN]
    deepeval_names = [name for name in metric_names
                      if name in METRIC_SPECS and METRIC_SPECS[name].group == DEEPEVAL]
    results.update(retrieval_results(sample, execution, retrieval_names))
    results.update(domain_results(sample, execution, domain_names))
    for name in deepeval_names:
        if name == "faithfulness" and execution.context_scope == "prompt_matched":
            spec = METRIC_SPECS[name]
            results[name] = MetricResult.not_applicable(name, "仅能从返回的 Prompt 中匹配部分引用片段，实际输入的完整知识上下文尚未确认，不能用于正式忠实度评分。", group=spec.group, version=spec.rule_version, context=spec.context_source)
            continue
        empty = empty_answer_score(name) if not execution.actual_output.strip() else None
        if empty is not None:
            results[name] = empty
    remaining = [name for name in deepeval_names if name not in results]
    results.update(run_deepeval_results(
        sample, execution.actual_output, execution.evidence_knowledge,
        execution.retrieval_context, execution.chunk_ids, remaining,
        judge, metadata,
    ))
    return [results.get(name) or _unknown(name) for name in metric_names]
