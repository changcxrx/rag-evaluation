from __future__ import annotations

import pytest

from eval_core import metrics
from eval_core.contracts import ExecutionResult, MetricResult
from eval_core.deepeval_adapter import run_deepeval_results
from eval_core.scoring import score_case


def _execution(**kwargs) -> ExecutionResult:
    base = {
        "actual_output": "检查天线与馈线接头，并测试驻波比。",
        "retrieval_context": ["检查天线与馈线接头。"],
        "evidence_knowledge": "[Document: 手册.pdf] 检查天线与馈线接头。",
        "evidence_chunks": [{"chunk_id": "chunk_1"}],
        "retrieval_rankings": {
            "final": {"executed": True, "available": True, "items": [
                {"rank": 1, "chunk_id": "other"},
                {"rank": 2, "chunk_id": "a"},
                {"rank": 3, "chunk_id": "b"},
            ]},
        },
        "execution_status": "completed",
    }
    base.update(kwargs)
    return ExecutionResult(**base)


def test_retrieval_metrics_formula() -> None:
    sample = {"input": "q", "gold_chunk_ids": ["a", "b"]}
    results = metrics.retrieval_results(
        sample, _execution(), ["hit_rate_at_k", "recall_at_k", "precision_at_k",
                               "mrr", "ndcg_at_k"])
    assert results["hit_rate_at_k"].score == 1.0
    assert results["recall_at_k"].score == 1.0
    assert results["precision_at_k"].score == 0.2
    assert results["mrr"].score == 0.5
    assert results["ndcg_at_k"].score == pytest.approx(0.693426, abs=1e-5)
    assert results["mrr"].extra["first_relevant_rank"] == 2


def test_retrieval_metrics_do_not_fake_missing_gold() -> None:
    results = metrics.retrieval_results(
        {"input": "q"}, _execution(), ["recall_at_k"])
    assert results["recall_at_k"].status == "not_applicable"
    assert results["recall_at_k"].score is None


def test_retrieval_unavailable_is_scoring_failed() -> None:
    execution = _execution(retrieval_rankings={
        "final": {"executed": True, "available": False, "reason": "no ranking"}})
    result = metrics.retrieval_results(
        {"gold_chunk_ids": ["a"]}, execution, ["recall_at_k"])["recall_at_k"]
    assert result.status == "scoring_failed"
    assert "no ranking" in result.error_message


def test_domain_key_facts_and_groups() -> None:
    sample = {
        "key_facts": [
            {"id": "f1", "expected": "天线", "required": True},
            {"id": "f2", "expected": "驻波比", "required": True},
            {"id": "f3", "expected": "不需要", "required": False},
        ],
        "evidence_groups": [
            {"id": "g1", "chunks": ["chunk_1"], "require": "all_of"},
            {"id": "g2", "chunks": ["missing"], "require": "any_of"},
        ],
        "expected_behavior": "answer",
    }
    results = metrics.domain_results(
        sample, _execution(), ["key_facts", "evidence_groups", "expected_behavior"])
    assert results["key_facts"].score == 1.0
    assert results["evidence_groups"].score == 0.5
    assert results["expected_behavior"].score == 1.0
    assert results["key_facts"].extra["details"][0]["covered"] is True


def test_score_case_marks_execution_failure() -> None:
    results = score_case({}, _execution(execution_status="failed",
                                        error_message="target 500"),
                         ["recall_at_k", "faithfulness"])
    assert [item.status for item in results] == [
        "execution_failed", "execution_failed"]
    assert all(item.error_message == "target 500" for item in results)


class _FakeCase:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class _FakeMetric:
    score = 0.75
    threshold = 0.5
    success = True
    reason = "correct and complete"

    def measure(self, case):
        return self.score


class _FakeJudge:
    def get_model_name(self):
        return "fake-judge"

    def begin_metric(self):
        pass

    def metric_telemetry(self):
        return {"token_usage": {"total_tokens": 12}, "judge_calls": 2}

    metric_prompts = ["prompt-one"]


def _fake_deepeval(monkeypatch):
    monkeypatch.setattr(
        "eval_core.deepeval_adapter._deepeval",
        lambda: ({}, object, _FakeCase, object),
    )
    monkeypatch.setattr(
        "eval_core.deepeval_adapter._build_metric",
        lambda name, judge: _FakeMetric(),
    )


def test_deepeval_adapter_uses_judge_and_records_telemetry(monkeypatch) -> None:
    _fake_deepeval(monkeypatch)
    results = run_deepeval_results(
        {"input": "q", "expected_output": "a"}, "a", "knowledge",
        ["chunk"], ["chunk_1"], ["faithfulness", "answer_correctness"], _FakeJudge(),
    )
    assert results["faithfulness"].score == 0.75
    assert results["faithfulness"].passed is True
    assert results["faithfulness"].extra["token_usage"] == {"total_tokens": 12}
    assert results["faithfulness"].extra["prompt_hash"].startswith("sha256:")
    assert results["faithfulness"].judge_model == "fake-judge"


def test_deepeval_empty_answer_is_real_zero(monkeypatch) -> None:
    _fake_deepeval(monkeypatch)
    results = run_deepeval_results(
        {"input": "q", "expected_output": "a"}, "", "knowledge",
        ["chunk"], ["chunk_1"], ["answer_correctness"], _FakeJudge(),
    )
    assert results["answer_correctness"].score == 0.0
    assert results["answer_correctness"].status == "completed"


def test_deepeval_missing_expected_is_not_applicable(monkeypatch) -> None:
    _fake_deepeval(monkeypatch)
    results = run_deepeval_results(
        {"input": "q"}, "a", "knowledge", ["chunk"], ["chunk_1"],
        ["answer_correctness"], _FakeJudge(),
    )
    assert results["answer_correctness"].status == "not_applicable"


def test_deepeval_isolates_metric_failure(monkeypatch) -> None:
    _fake_deepeval(monkeypatch)

    class Broken(_FakeMetric):
        def measure(self, case):
            raise RuntimeError("judge rejected")

    monkeypatch.setattr(
        "eval_core.deepeval_adapter._build_metric",
        lambda name, judge: Broken(),
    )
    result = run_deepeval_results(
        {"input": "q", "expected_output": "a"}, "a", "knowledge",
        ["chunk"], ["chunk_1"], ["faithfulness"], _FakeJudge(),
    )["faithfulness"]
    assert result.status == "scoring_failed"
    assert "judge rejected" in result.error_message


def test_metric_catalog_contains_all_16_names() -> None:
    names = {item["name"] for item in metrics.catalog()}
    assert len(names) == 16
    assert {"hit_rate_at_k", "key_facts", "instruction_following"} <= names
    assert MetricResult("x").status == "completed"


def test_english_reason_is_translated_without_changing_score(monkeypatch):
    _fake_deepeval(monkeypatch)
    class Judge(_FakeJudge):
        def generate(self, prompt):
            assert "The score" in prompt
            return "得分为 0.75，回答与问题相关。"
    monkeypatch.setattr("eval_core.deepeval_adapter._chinese_reason", __import__("eval_core.deepeval_adapter", fromlist=["_chinese_reason"])._chinese_reason)
    from eval_core.deepeval_adapter import _chinese_reason
    text, extra = _chinese_reason("The score is 0.75 because the answer is relevant.", Judge())
    assert text.startswith("得分") and extra["original_reason"].startswith("The score")
    text, extra = _chinese_reason("The score is 0.75", _FakeJudge())
    assert "转换" in text and extra["reason_translation_failed"]


def test_unverified_prompt_matches_do_not_become_formal_faithfulness():
    results = score_case({"input": "q"}, _execution(context_scope="prompt_matched"), ["faithfulness"])
    assert results[0].status == "not_applicable"
    assert results[0].score is None
    assert "尚未确认" in results[0].reason
