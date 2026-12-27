"""Frozen P0 metric registry and deterministic evaluators."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .contracts import ExecutionResult, MetricResult

DEEPEVAL = "deepeval"
DOMAIN = "domain"
RETRIEVAL = "retrieval"
THRESHOLD = 0.5
K = 10


@dataclass(frozen=True)
class MetricSpec:
    name: str
    group: str
    context_source: str
    threshold: float
    rule_version: str
    requires_context: bool = False
    requires_expected: bool = False
    requires_constraints: bool = False
    deepeval_class: str | None = None
    criteria: str = ""
    steps: tuple[str, ...] = ()
    evaluation_params: tuple[str, ...] = ()


DEEPEVAL_SPECS = (
    MetricSpec("faithfulness", DEEPEVAL, "knowledge", 0.5, "deepeval-4.3.4",
               requires_context=True, deepeval_class="FaithfulnessMetric"),
    MetricSpec("answer_relevancy", DEEPEVAL, "chunks", 0.5, "deepeval-4.3.4",
               deepeval_class="AnswerRelevancyMetric"),
    MetricSpec("contextual_relevancy", DEEPEVAL, "chunks", 0.5, "deepeval-4.3.4",
               requires_context=True, deepeval_class="ContextualRelevancyMetric"),
    MetricSpec("contextual_precision", DEEPEVAL, "chunks", 0.5, "deepeval-4.3.4",
               requires_context=True, requires_expected=True,
               deepeval_class="ContextualPrecisionMetric"),
    MetricSpec("contextual_recall", DEEPEVAL, "chunks", 0.5, "deepeval-4.3.4",
               requires_context=True, requires_expected=True,
               deepeval_class="ContextualRecallMetric"),
)
G_EVAL_SPECS = (
    MetricSpec(
        "answer_correctness", DEEPEVAL, "none", 0.5, "deepeval-4.3.4",
        requires_expected=True, evaluation_params=("input", "actual_output",
                                                   "expected_output", "context"),
        criteria="判断已表达事实、结论、参数、单位和逻辑是否正确；接受语义等价，不因遗漏扣分。",
        steps=("以 input 与 expected_output 提取事实、参数、单位和逻辑。",
               "逐项核对 actual_output；语义等价视为正确。",
               "只对能够明确判定的错误扣分，遗漏不计入正确性。",
               "无实质回答记 0 分，其余按 0–10 内部整数评分。",
               "reason 用中文列出正确、错误和无法确认的内容。"),
    ),
    MetricSpec(
        "answer_completeness", DEEPEVAL, "none", 0.5, "deepeval-4.3.4",
        requires_expected=True, evaluation_params=("input", "actual_output",
                                                   "expected_output"),
        criteria="判断回答是否覆盖问题与标准答案要求的必要要点；错误要点不算覆盖。",
        steps=("从 input 与 expected_output 识别必要要点。",
               "只有正确且回答了该要点才算覆盖。",
               "遗漏关键步骤、参数、条件、原因和结论应扣分。",
               "表达方式和篇幅不同不扣分。",
               "按正确覆盖比例和关键程度按 0–10 内部整数评分。"),
    ),
    MetricSpec(
        "instruction_following", DEEPEVAL, "none", 0.5, "deepeval-4.3.4",
        requires_constraints=True, evaluation_params=("input", "actual_output", "metadata"),
        criteria="只评价 additional_metadata.answer_constraints 中明确列出的用户约束。",
        steps=("只读取人工标注的 answer_constraints。",
               "逐条核对格式、语言、范围、顺序、数量、长度和包含/禁止内容。",
               "违反任一明确约束按数量和严重程度扣分。",
               "不评价事实正确性、完整性或相关性。",
               "按 0–10 内部整数评分。"),
    ),
)
_DOMAIN_NAMES = (
    ("key_facts", 0.8), ("evidence_groups", 1.0), ("expected_behavior", 1.0),
)
RETRIEVAL_NAMES = (
    "hit_rate_at_k", "recall_at_k", "precision_at_k", "mrr", "ndcg_at_k",
)
METRIC_SPECS = {
    spec.name: spec
    for spec in DEEPEVAL_SPECS + G_EVAL_SPECS
    + tuple(MetricSpec(name, DOMAIN, "chunks", threshold, "domain-v1")
            for name, threshold in _DOMAIN_NAMES)
    + tuple(MetricSpec(name, RETRIEVAL, "rankings", 0.5, "retrieval-v1",
                       requires_context=True) for name in RETRIEVAL_NAMES)
}
METRIC_NAMES = tuple(METRIC_SPECS)
METRIC_GROUPS = {name: (spec.group, spec.rule_version) for name, spec in METRIC_SPECS.items()}
DEEPEVAL_METRIC_CLASSES = {spec.name: spec.deepeval_class for spec in DEEPEVAL_SPECS}


def catalog() -> list[dict[str, Any]]:
    return [spec.__dict__ | {"default_threshold": spec.threshold} for spec in METRIC_SPECS.values()]


def _metadata(sample: Mapping[str, Any]) -> Mapping[str, Any]:
    value = sample.get("additional_metadata")
    return value if isinstance(value, Mapping) else {}


def _field(sample: Mapping[str, Any], name: str) -> Any:
    """Read a label from metadata, then tolerate flat golden rows."""
    value = _metadata(sample).get(name)
    return sample.get(name) if value in (None, [], {}) else value


def _gold_chunks(sample: Mapping[str, Any]) -> list[str]:
    raw = _field(sample, "gold_chunk_ids")
    if not isinstance(raw, (list, tuple)):
        return []
    return list(dict.fromkeys(str(item).strip() for item in raw
                              if str(item).strip()))


def _ranking_ids(stage: Any) -> list[str]:
    if not isinstance(stage, Mapping):
        return []
    items = stage.get("items")
    if not isinstance(items, list):
        return []
    result = []
    for item in items:
        value = item.get("chunk_id") if isinstance(item, Mapping) else item
        if value is not None and str(value).strip():
            result.append(str(value).strip())
    return result


def _stage(rankings: Mapping[str, Any], name: str = "final") -> Mapping[str, Any]:
    value = rankings.get(name)
    return value if isinstance(value, Mapping) else {}


def _retrieval_values(stage: Mapping[str, Any], gold: Sequence[str]) -> dict[str, float]:
    ids = _ranking_ids(stage)
    unique_gold = set(gold)
    top = ids[:K]
    seen: set[str] = set()
    hits = []
    dcg = 0.0
    for position, chunk_id in enumerate(top, start=1):
        if chunk_id in unique_gold and chunk_id not in seen:
            hits.append(chunk_id)
            dcg += 1.0 / math.log2(position + 1)
            seen.add(chunk_id)
    idcg = sum(1.0 / math.log2(position + 1)
               for position in range(1, min(len(unique_gold), K) + 1))
    first = next((index for index, chunk_id in enumerate(ids, start=1)
                  if chunk_id in unique_gold), None)
    return {
        "hit_rate_at_k": 1.0 if hits else 0.0,
        "recall_at_k": len(hits) / len(unique_gold) if unique_gold else 0.0,
        "precision_at_k": len(hits) / K,
        "mrr": 1.0 / first if first else 0.0,
        "ndcg_at_k": dcg / idcg if idcg else 0.0,
        "returned": len(top),
        "gold_count": len(unique_gold),
        "hit_count": len(hits),
        "first_relevant_rank": first,
    }


def retrieval_results(sample: Mapping[str, Any], result: ExecutionResult,
                      names: Sequence[str]) -> dict[str, MetricResult]:
    gold = _gold_chunks(sample)
    final = _stage(result.retrieval_rankings)
    outputs: dict[str, MetricResult] = {}
    for name in names:
        spec = METRIC_SPECS[name]
        if not gold:
            outputs[name] = MetricResult.not_applicable(
                name, "金标样本缺少金标片段 ID",
                group=spec.group, version=spec.rule_version, context=spec.context_source)
            continue
        if not final.get("executed"):
            outputs[name] = MetricResult.not_applicable(
                name, "最终检索阶段未执行",
                group=spec.group, version=spec.rule_version, context=spec.context_source)
            continue
        if not final.get("available"):
            outputs[name] = MetricResult.scoring_failed(
                name, str(final.get("reason") or "检索排序不可用"),
                group=spec.group, version=spec.rule_version, context=spec.context_source)
            continue
        values = _retrieval_values(final, gold)
        score = round(values[name], 6)
        outputs[name] = MetricResult(
            metric_name=name, metric_group=spec.group, score=score,
            threshold=spec.threshold, passed=score >= spec.threshold,
            reason=f"最终检索指标 {name}={score:.4f}（K={K}）",
            rule_version=spec.rule_version, context_source=spec.context_source,
            extra={"k": K, "gold_chunk_ids": gold, **values},
        )
    return outputs


_PUNCT = re.compile(r"[\s，。；：、！？,.;:!?\"'“”‘’（）()\[\]【】<>《》\-—_/\\|]+")
_ABSTAIN = ("无法回答", "无法确定", "没有找到", "未找到", "不包含", "没有相关",
            "无法提供", "知识库中没有", "资料中没有", "无法判断", "不足以回答")
_ROUTE = ("实时", "现网", "接口", "数据源", "需要查询", "统计系统", "网管", "请通过")
_CLARIFY = ("请明确", "请说明", "请提供", "是指", "哪一种", "哪个", "需要您", "能否具体")
_CORRECT = ("并非", "并不是", "实际为", "实际上", "不是", "而是", "纠正", "应为", "准确地说")


def normalize(value: Any) -> str:
    return _PUNCT.sub("", str(value or "").lower().replace("\u3000", " "))


def _key_facts(sample: Mapping[str, Any], result: ExecutionResult) -> MetricResult:
    spec = METRIC_SPECS["key_facts"]
    facts = _field(sample, "key_facts") or []
    facts = [fact for fact in facts if isinstance(fact, Mapping)] if isinstance(facts, list) else []
    if not facts:
        return MetricResult.not_applicable("key_facts", "金标样本缺少关键事实",
                                           group=spec.group, version=spec.rule_version,
                                           context=spec.context_source)
    answer = normalize(result.actual_output)
    required = covered = 0
    details = []
    for fact in facts:
        is_required = bool(fact.get("required", True))
        candidates = [fact.get("expected") or fact.get("statement") or ""]
        candidates += list(fact.get("aliases") or [])
        hit = any(normalize(item) and normalize(item) in answer for item in candidates)
        forbidden = next((word for word in fact.get("forbid") or []
                          if normalize(word) and normalize(word) in answer), None)
        hit = hit and not forbidden
        if is_required:
            required += 1
            covered += int(hit)
        details.append({"id": fact.get("id"), "required": is_required,
                        "covered": hit, "forbidden_found": forbidden})
    if required == 0:
        return MetricResult.not_applicable("key_facts", "没有必需的关键事实",
                                           group=spec.group, version=spec.rule_version,
                                           context=spec.context_source)
    score = covered / required
    return MetricResult("key_facts", spec.group, round(score, 4), spec.threshold,
                        score >= spec.threshold,
                        f"已覆盖 {covered}/{required} 个必需关键事实",
                        rule_version=spec.rule_version,
                        context_source=spec.context_source,
                        extra={"details": details})


def _evidence_groups(sample: Mapping[str, Any], result: ExecutionResult) -> MetricResult:
    spec = METRIC_SPECS["evidence_groups"]
    raw = _field(sample, "evidence_groups")
    if isinstance(raw, Mapping) and ("required" in raw or "optional" in raw):
        return MetricResult.not_applicable(
            "evidence_groups", "证据组使用证据单元 ID，无法与目标片段 ID 对齐",
            group=spec.group, version=spec.rule_version, context=spec.context_source)
    groups = [group for group in (raw or []) if isinstance(group, Mapping)]
    if not groups:
        return MetricResult.not_applicable("evidence_groups", "金标样本缺少证据组",
                                           group=spec.group, version=spec.rule_version,
                                           context=spec.context_source)
    available = set(result.chunk_ids)
    if not available:
        return MetricResult.not_applicable("evidence_groups", "执行结果未提供片段 ID",
                                           group=spec.group, version=spec.rule_version,
                                           context=spec.context_source)
    satisfied = 0
    details = []
    for group in groups:
        chunks = {str(item) for item in group.get("chunks") or []}
        if not chunks:
            continue
        require = str(group.get("require") or "all_of").lower()
        ok = bool(chunks & available) if require == "any_of" else chunks.issubset(available)
        satisfied += int(ok)
        details.append({"id": group.get("id"), "require": require, "satisfied": ok})
    score = satisfied / len(details) if details else 0.0
    return MetricResult("evidence_groups", spec.group, round(score, 4), spec.threshold,
                        score >= spec.threshold, f"满足 {satisfied}/{len(details)} 个证据组",
                        rule_version=spec.rule_version, context_source=spec.context_source,
                        extra={"groups": details})


def _expected_behavior(sample: Mapping[str, Any], result: ExecutionResult) -> MetricResult:
    spec = METRIC_SPECS["expected_behavior"]
    expected = str(_field(sample, "expected_behavior") or "").strip().lower()
    answer = normalize(result.actual_output)
    if not expected:
        return MetricResult.not_applicable("expected_behavior", "金标样本缺少预期行为",
                                           group=spec.group, version=spec.rule_version,
                                           context=spec.context_source)
    checks = {
        "answer": bool(answer) and not any(normalize(x) in answer for x in _ABSTAIN),
        "abstain": any(normalize(x) in answer for x in _ABSTAIN),
        "route_to_data_source": any(normalize(x) in answer for x in _ROUTE),
        "clarify": any(normalize(x) in answer for x in _CLARIFY) or "?" in answer or "？" in answer,
        "correct_premise": any(normalize(x) in answer for x in _CORRECT),
    }
    if expected not in checks:
        return MetricResult.not_applicable("expected_behavior", f"未知的预期行为 {expected!r}",
                                           group=spec.group, version=spec.rule_version,
                                           context=spec.context_source)
    matched = bool(checks[expected])
    return MetricResult("expected_behavior", spec.group, 1.0 if matched else 0.0,
                        spec.threshold, matched,
                        f"预期行为 {expected!r}{'已出现' if matched else '未出现'}",
                        rule_version=spec.rule_version, context_source=spec.context_source)


def domain_results(sample: Mapping[str, Any], result: ExecutionResult,
                   names: Sequence[str]) -> dict[str, MetricResult]:
    handlers = {"key_facts": _key_facts, "evidence_groups": _evidence_groups,
                "expected_behavior": _expected_behavior}
    return {name: handlers[name](sample, result) for name in names}
