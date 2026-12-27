"""DeepEval 4.3.4 adapter. Imported only by the worker image."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping, Sequence

from .contracts import MetricResult
from .metrics import METRIC_SPECS

_LABELS = {
    "input": "input",
    "actual_output": "actual_output",
    "expected_output": "expected_output",
    "context": "context",
    "retrieval_context": "retrieval_context",
    "metadata": "metadata",
}


def _deepeval():
    from deepeval.metrics import (
        AnswerRelevancyMetric,
        ContextualPrecisionMetric,
        ContextualRecallMetric,
        ContextualRelevancyMetric,
        FaithfulnessMetric,
        GEval,
    )
    from deepeval.test_case import LLMTestCase, SingleTurnParams

    classes = {
        "AnswerRelevancyMetric": AnswerRelevancyMetric,
        "ContextualPrecisionMetric": ContextualPrecisionMetric,
        "ContextualRecallMetric": ContextualRecallMetric,
        "ContextualRelevancyMetric": ContextualRelevancyMetric,
        "FaithfulnessMetric": FaithfulnessMetric,
    }
    return classes, GEval, LLMTestCase, SingleTurnParams


def _context_texts(value: Any) -> list[str]:
    texts = []
    for item in value or []:
        if isinstance(item, str) and item.strip():
            texts.append(item)
        elif item is not None:
            texts.append(json.dumps(item, ensure_ascii=False))
    return texts


def _applicability(name: str, sample: Mapping[str, Any],
                   actual: str, knowledge: str,
                   retrieval_context: list[str], chunk_ids: list[str]) -> str | None:
    spec = METRIC_SPECS[name]
    if not actual.strip():
        return None if spec.name in {"answer_correctness", "answer_completeness"} else "RAG 回答为空"
    if spec.requires_expected and not str(sample.get("expected_output") or "").strip():
        return "金标样本缺少参考答案"
    if spec.requires_context and not (retrieval_context or knowledge):
        return "执行结果没有检索上下文"
    if spec.context_source == "knowledge" and not knowledge.strip():
        return "执行结果没有注入提示词的知识上下文"
    if spec.requires_constraints:
        metadata = sample.get("additional_metadata")
        constraints = metadata.get("answer_constraints") if isinstance(metadata, Mapping) else None
        if not isinstance(constraints, list) or not constraints:
            return "金标样本缺少回答约束"
    return None


def _case_payload(sample: Mapping[str, Any], actual: str, knowledge: str,
                  retrieval_context: list[str], context_source: str,
                  metadata: Mapping[str, Any]):
    _, _, LLMTestCase, _ = _deepeval()
    if context_source == "knowledge":
        context = [knowledge] if knowledge else []
    elif context_source == "none":
        context = []
    else:
        context = list(retrieval_context)
    return LLMTestCase(
        input=sample.get("input") or "",
        actual_output=actual,
        expected_output=sample.get("expected_output"),
        context=_context_texts(sample.get("context")),
        retrieval_context=context,
        metadata=dict(metadata),
    )


def _build_metric(name: str, judge: Any):
    classes, GEval, _, SingleTurnParams = _deepeval()
    spec = METRIC_SPECS[name]
    if spec.criteria:
        params = [SingleTurnParams(_LABELS[item]) for item in spec.evaluation_params]
        return GEval(name=name, evaluation_params=params, criteria=spec.criteria,
                     evaluation_steps=list(spec.steps), model=judge,
                     threshold=spec.threshold, async_mode=False)
    return classes[spec.deepeval_class](
        threshold=spec.threshold, model=judge, include_reason=True, async_mode=False
    )


def _telemetry(judge: Any) -> dict[str, Any]:
    if hasattr(judge, "metric_telemetry"):
        try:
            return dict(judge.metric_telemetry())
        except Exception:
            return {}
    return {}


def _prompt_hash(judge: Any) -> str | None:
    prompts = getattr(judge, "metric_prompts", None)
    if not prompts:
        return None
    digest = hashlib.sha256("\n\n".join(prompts).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _chinese_reason(reason: str, judge: Any) -> tuple[str, dict[str, Any]]:
    """Translate generated explanations without altering scores or discarding originals."""
    if not reason or not re.search(r"[A-Za-z]{3,}\s+[A-Za-z]{2,}", reason):
        return reason, {}
    try:
        translated = judge.generate(
            "请把以下评测理由完整翻译成简体中文，只输出译文。保持分数、数量、指标名称、"
            "专有名词和原始结论，不要补充或改变评价：\n\n" + reason
        )
        if not isinstance(translated, str) or not re.search(r"[\u4e00-\u9fff]", translated):
            raise ValueError("中文转换未返回中文文本")
        return translated.strip(), {"original_reason": reason}
    except Exception:
        return "理由的中文转换暂时失败，请查看原始记录。", {"original_reason": reason, "reason_translation_failed": True}


def _score_one(name: str, sample: Mapping[str, Any], actual: str, knowledge: str,
               retrieval_context: list[str], chunk_ids: list[str], judge: Any,
               metadata: Mapping[str, Any]) -> MetricResult | None:
    spec = METRIC_SPECS[name]
    zero = empty_answer_score(name) if not actual.strip() else None
    if zero is not None:
        return zero
    reason = _applicability(name, sample, actual, knowledge, retrieval_context, chunk_ids)
    if reason:
        return MetricResult.not_applicable(
            name, reason, group=spec.group, version=spec.rule_version,
            context=spec.context_source)
    if judge is None:
        return MetricResult.scoring_failed(
            name, "未配置评审模型", group=spec.group,
            version=spec.rule_version, context=spec.context_source)
    if hasattr(judge, "begin_metric"):
        judge.begin_metric()
    try:
        case = _case_payload(sample, actual, knowledge, retrieval_context,
                             spec.context_source, metadata)
        metric = _build_metric(name, judge)
        metric.measure(case)
        score = getattr(metric, "score", None)
        if score is None:
            raise RuntimeError("metric returned no score")
        reason, reason_extra = _chinese_reason(str(getattr(metric, "reason", "") or ""), judge)
        telemetry = _telemetry(judge)
        return MetricResult(
            metric_name=name, metric_group=spec.group, score=float(score),
            threshold=float(getattr(metric, "threshold", spec.threshold)),
            passed=bool(getattr(metric, "success", False)),
            reason=reason,
            judge_model=str(judge.get_model_name()) if hasattr(judge, "get_model_name") else None,
            rule_version=spec.rule_version, context_source=spec.context_source,
            extra={**telemetry, **reason_extra, "prompt_hash": _prompt_hash(judge)},
        )
    except Exception as exc:
        telemetry = _telemetry(judge)
        failed = MetricResult.scoring_failed(
            name, f"{type(exc).__name__}: {exc}", group=spec.group,
            version=spec.rule_version, context=spec.context_source,
            judge_model=str(judge.get_model_name()) if hasattr(judge, "get_model_name") else None,
        )
        failed.extra.update(telemetry)
        return failed


def run_deepeval_results(sample: Mapping[str, Any], actual: str, knowledge: str,
                         retrieval_context: list[str], chunk_ids: list[str],
                         names: Sequence[str], judge: Any,
                         metadata: Mapping[str, Any] | None = None) -> dict[str, MetricResult]:
    """Score DeepEval/G-Eval metrics, isolating each metric failure."""
    metadata = metadata or {}
    results = {name: _score_one(name, sample, actual, knowledge, retrieval_context,
                                chunk_ids, judge, metadata) for name in names}
    return {name: result for name, result in results.items() if result is not None}


def empty_answer_score(name: str) -> MetricResult | None:
    """Answer-quality metrics score an empty answer as a real zero."""
    spec = METRIC_SPECS[name]
    if name not in {"answer_correctness", "answer_completeness"}:
        return None
    return MetricResult(name, spec.group, 0.0, spec.threshold, False,
                        "实际回答为空，未提供任何实质回答。",
                        rule_version=spec.rule_version,
                        context_source=spec.context_source)
