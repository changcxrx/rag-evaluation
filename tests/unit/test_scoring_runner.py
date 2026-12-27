from __future__ import annotations

from eval_worker.protocol import ProtocolError, TaskMessage
from eval_worker.scoring import ScoringRunner


class _Client:
    def __init__(self):
        self.posted = []
        self.batches = []
        self.completed = []

    def plan(self, run_id):
        return {
            "run_id": run_id, "metric_names": ["hit_rate_at_k", "faithfulness"],
            "judge_model_ref": None,
            "cases": [{
                "case_id": "q-1",
                "metrics": {},
                "golden": {"input": "q", "expected_output": "a",
                           "additional_metadata": {"gold_chunk_ids": ["c1"]}},
                "execution": {
                    "actual_output": "a", "evidence_knowledge": "a",
                    "execution_status": "completed",
                    "retrieval_rankings": {"final": {"executed": True, "available": True,
                                                     "items": [{"chunk_id": "c1"}]}},
                },
            }],
        }

    def post_results(self, run_id, cases):
        self.posted.append((run_id, cases))
        return {"written": 2}

    def batch_status(self, run_id, batch_id, status, error=None):
        self.batches.append((run_id, batch_id, status))

    def complete(self, run_id):
        self.completed.append(run_id)
        return {"scoring_status": "completed"}


def test_runner_scores_persisted_case_and_acks_contract() -> None:
    client = _Client()
    runner = ScoringRunner(settings=None, client=client)
    message = TaskMessage.from_stream_fields({"message": (
        '{"schema_version":1,"run_id":"r1","tenant_id":"w1",'
        '"dataset_version_id":"v1","batch_id":"b1","case_ids":["q-1"],'
        '"attempt":0,"trace_id":"t1","created_at":1}'
    )})
    state = runner.handle(message)
    assert state["scoring_status"] == "completed"
    assert client.batches == [("r1", "b1", "completed")]
    assert client.completed == ["r1"]
    metrics = {item["metric_name"]: item for item in client.posted[0][1][0]["metrics"]}
    assert metrics["hit_rate_at_k"]["score"] == 1.0
    assert metrics["faithfulness"]["status"] == "scoring_failed"


def test_runner_skips_already_terminal_metrics() -> None:
    client = _Client()
    plan = client.plan("r1")
    plan["cases"][0]["metrics"] = {"hit_rate_at_k": "completed",
                                   "faithfulness": "not_applicable"}
    client.plan = lambda run_id: plan
    runner = ScoringRunner(settings=None, client=client)
    message = TaskMessage("r1", "w1", "v1", "b1", ("q-1",), 0, "t1", 1)
    runner.handle(message)
    assert client.posted == []


def test_protocol_rejects_wrong_version_and_bad_case_ids() -> None:
    base = {"schema_version": 2, "run_id": "r1", "dataset_version_id": "v1",
            "batch_id": "b1", "case_ids": ["q-1"], "attempt": 0,
            "trace_id": "t1", "created_at": 1}
    import json
    try:
        TaskMessage.from_stream_fields({"message": json.dumps(base)})
    except ProtocolError as exc:
        assert "unsupported" in str(exc)
    else:
        raise AssertionError("wrong schema version accepted")
    base["schema_version"] = 1
    base["case_ids"] = []
    try:
        TaskMessage.from_stream_fields({"message": json.dumps(base)})
    except ProtocolError as exc:
        assert "case_ids" in str(exc)
    else:
        raise AssertionError("empty case_ids accepted")
