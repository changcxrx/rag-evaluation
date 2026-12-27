"""P3.2 scoring runner: plan -> deterministic/DeepEval scoring -> persist."""

from __future__ import annotations

import logging
from typing import Any

from eval_core.contracts import ExecutionResult
from eval_core.judge import JudgeModel
from eval_core.scoring import score_case
from eval_platform.config import Settings

from .client import WorkerClient
from .protocol import TaskMessage

logger = logging.getLogger("eval_worker")


def _execution(payload: dict[str, Any]) -> ExecutionResult:
    return ExecutionResult(
        actual_output=str(payload.get("actual_output") or ""),
        retrieval_context=list(payload.get("retrieval_context") or []),
        evidence_knowledge=str(payload.get("evidence_knowledge") or ""),
        evidence_chunks=list(payload.get("evidence_chunks") or []),
        retrieval_rankings=dict(payload.get("retrieval_rankings") or {}),
        token_usage=dict(payload.get("token_usage") or {}),
        execution_status=str(payload.get("execution_status") or "failed"),
        failure_kind=str(payload.get("failure_kind") or ""),
        error_message=str(payload.get("error_message") or ""),
        context_scope=str(payload.get("context_scope") or ""),
        latency_ms=int(payload.get("latency_ms") or 0),
    )


def _judge(plan: dict[str, Any], client: WorkerClient):
    ref = plan.get("judge_model_ref")
    if not ref:
        return None
    try:
        return JudgeModel(client, str(ref["judge_model_id"]), str(ref["model_name"]),
                          float((ref.get("params") or {}).get("temperature") or 0.0))
    except Exception:
        logger.exception("judge_init_failed")
        return None


class ScoringRunner:
    def __init__(self, settings: Settings, client: WorkerClient | None = None) -> None:
        self.settings = settings
        self.client = client or WorkerClient(settings)

    def handle(self, message: TaskMessage) -> dict[str, Any]:
        plan = self.client.plan(message.run_id)
        judge = _judge(plan, self.client)
        payloads = [self._case(case, plan, judge) for case in plan.get("cases", [])
                    if str(case.get("case_id")) in message.case_ids]
        payloads = [item for item in payloads if item["metrics"]]
        if payloads:
            self.client.post_results(message.run_id, payloads)
        self.client.batch_status(message.run_id, message.batch_id, "completed")
        return self.client.complete(message.run_id)

    def _case(self, case: dict[str, Any], plan: dict[str, Any], judge: Any) -> dict[str, Any]:
        names = list(plan.get("metric_names") or [])
        existing = case.get("metrics") or {}
        names = [name for name in names
                 if existing.get(name) not in {"completed", "not_applicable", "execution_failed"}]
        results = score_case(case.get("golden") or {}, _execution(case.get("execution") or {}),
                             names, judge)
        return {"case_id": case.get("case_id"),
                "metrics": [result.to_dict() for result in results]}
