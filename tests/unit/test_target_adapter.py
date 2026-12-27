from __future__ import annotations

from datetime import datetime

import pytest

from eval_target.adapters import AdapterRegistry, LegacyGoChatAdapter
from eval_target.client import HttpResponse
from eval_target.errors import (
    TargetAuthFailed,
    TargetEmptyAnswer,
    TargetUpstreamError,
    UnsupportedContract,
)
from eval_target.models import ExecuteRequest, Target


def make_target(adapter_name: str | None = None) -> Target:
    now = datetime(2026, 12, 7, 0, 0, 0)
    return Target(
        target_id="a" * 32,
        workspace_id="b" * 32,
        name="legacy",
        description=None,
        base_url="http://127.0.0.1:9384",
        adapter_name=adapter_name,
        auth_type="legacy_api_token",
        contract_version=None,
        enabled=True,
        verify_tls=True,
        timeout_ms=60000,
        max_concurrency=4,
        health_status="unknown",
        last_probe_at=None,
        last_probe_error=None,
        product_version=None,
        build_version=None,
        git_commit=None,
        capabilities=None,
        credential_fingerprint=None,
        created_by="c" * 32,
        created_at=now,
        updated_at=now,
    )


class FakeClient:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def request(self, method, path, token=None, body=None, timeout_s=None):
        self.calls.append(
            {
                "method": method,
                "path": path,
                "token": token,
                "body": body,
                "timeout_s": timeout_s,
            }
        )
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def install(adapter, monkeypatch, responses):
    client = FakeClient(responses)
    monkeypatch.setattr(adapter, "_client", lambda target: client)
    return client


def test_execute_maps_answer_evidence_and_rankings(monkeypatch) -> None:
    adapter = LegacyGoChatAdapter()
    payload = {
        "code": 0,
        "data": {
            "answer": "整机保修期为 12 个月。",
            "reference": {
                "chunks": [
                    {
                        "id": "chunk_1",
                        "content": "整机保修期为 12 个月。",
                        "document_id": "doc_1",
                        "document_name": "手册.pdf",
                        "dataset_id": "kb_1",
                        "similarity": 0.93,
                    }
                ]
            },
            "knowledge": "[Document: 手册.pdf]\n整机保修期为 12 个月。",
            "retrieval_rankings": {
                "initial": {"items": [{"rank": 1, "chunk_id": "chunk_1"}]},
                "final": {"items": [{"rank": 1, "chunk_id": "chunk_1", "score": 0.93}]},
            },
        },
    }
    client = install(adapter, monkeypatch, [HttpResponse(200, payload)])
    result = adapter.execute(
        make_target(),
        "token",
        ExecuteRequest(request_id="req_12345", chat_id="chat_1", question="保修期？"),
    )
    assert result.answer == "整机保修期为 12 个月。"
    assert result.reference_chunks[0]["chunk_id"] == "chunk_1"
    assert result.knowledge.startswith("[Document:")
    assert result.retrieval_rankings["k"] == 1
    assert result.context_scope == "prompt"
    assert "retrieval_context" in result.capabilities_used
    assert "prompt_context" in result.capabilities_used
    body = client.calls[0]["body"]
    assert body["stream"] is False
    assert body["store_history"] is False
    assert body["pass_all_history_messages"] is True
    assert body["include_evidence"] is True
    assert "messages" not in body


def test_execute_without_knowledge_is_retrieved(monkeypatch) -> None:
    adapter = LegacyGoChatAdapter()
    payload = {
        "code": 0,
        "data": {
            "answer": "answer",
            "reference": {"chunks": [{"id": "c1", "content": "ctx"}]},
        },
    }
    install(adapter, monkeypatch, [HttpResponse(200, payload)])
    result = adapter.execute(
        make_target(),
        "token",
        ExecuteRequest(request_id="req_12345", chat_id="chat_1", question="q"),
    )
    assert result.knowledge is None
    assert result.context_scope == "retrieved"
    assert result.retrieval_rankings is None


def test_execute_empty_knowledge_is_none(monkeypatch) -> None:
    adapter = LegacyGoChatAdapter()
    payload = {"code": 0, "data": {"answer": "answer", "knowledge": ""}}
    install(adapter, monkeypatch, [HttpResponse(200, payload)])
    result = adapter.execute(
        make_target(),
        "token",
        ExecuteRequest(request_id="req_12345", chat_id="chat_1", question="q"),
    )
    assert result.knowledge is None
    assert result.context_scope == "none"
    assert "prompt_context" not in result.capabilities_used


def test_execute_empty_answer_and_error_marker(monkeypatch) -> None:
    adapter = LegacyGoChatAdapter()
    install(adapter, monkeypatch, [HttpResponse(200, {"code": 0, "data": {"answer": ""}})])
    with pytest.raises(TargetEmptyAnswer):
        adapter.execute(
            make_target(), "token",
            ExecuteRequest(request_id="req_12345", chat_id="chat_1", question="q"),
        )
    install(
        adapter,
        monkeypatch,
        [HttpResponse(200, {"code": 0, "data": {"answer": "**ERROR** boom"}})],
    )
    with pytest.raises(TargetUpstreamError):
        adapter.execute(
            make_target(), "token",
            ExecuteRequest(request_id="req_12345", chat_id="chat_1", question="q"),
        )


def test_execute_auth_failure(monkeypatch) -> None:
    adapter = LegacyGoChatAdapter()
    install(adapter, monkeypatch, [HttpResponse(401, {"code": 401})])
    with pytest.raises(TargetAuthFailed):
        adapter.execute(
            make_target(), "token",
            ExecuteRequest(request_id="req_12345", chat_id="chat_1", question="q"),
        )


def test_probe_detects_legacy_catalogs(monkeypatch) -> None:
    adapter = LegacyGoChatAdapter()
    install(
        adapter,
        monkeypatch,
        [
            HttpResponse(200, {"code": 0, "data": "3f2dfa7"}),
            HttpResponse(404, {"code": 404}),
            HttpResponse(200, {"code": 0, "data": {"chats": [], "total": 0}}),
            HttpResponse(200, {"code": 0, "data": []}),
        ],
    )
    result = adapter.probe(make_target(), "token")
    assert result.adapter_name == "legacy_go_chat"
    assert result.contract_version == "legacy"
    assert result.health_status == "ok"
    assert result.git_commit == "3f2dfa7"
    assert result.capabilities["execute"]["supported"] is True


def test_registry_rejects_unknown_adapter() -> None:
    with pytest.raises(UnsupportedContract):
        AdapterRegistry().resolve(make_target("unknown_adapter"))


def test_react_adapter_login_and_execute(monkeypatch):
    from dataclasses import replace
    from eval_target.adapters import RagReactV1Adapter
    target = replace(make_target("rag_react_v1"), auth_type="username_password")
    adapter = AdapterRegistry().resolve(target)
    assert isinstance(adapter, RagReactV1Adapter)
    client = install(adapter, monkeypatch, [
        HttpResponse(200, {"code": 0, "data": {}}, "Bearer session-token"),
        HttpResponse(200, {"code": 0, "data": {"answer": "answer", "reference": {"chunks": []}}}),
    ])
    result = adapter.execute(target, '{"email":"user@example.com","password":"test-secret"}', ExecuteRequest(request_id="x", chat_id="chat", question="question"))
    assert result.answer == "answer"
    assert client.calls[0]["path"] == "/api/v1/auth/login"
    assert client.calls[0]["body"]["password"] != "test-secret"
    assert client.calls[1]["token"] == "session-token"
    assert client.calls[1]["body"]["store_history"] is False


def test_react_rejects_failed_login(monkeypatch):
    from dataclasses import replace
    from eval_target.adapters import RagReactV1Adapter
    target = replace(make_target("rag_react_v1"), auth_type="username_password")
    adapter = RagReactV1Adapter()
    install(adapter, monkeypatch, [HttpResponse(200, {"code": 401, "message": "bad credentials"})])
    with pytest.raises(TargetAuthFailed):
        adapter.list_chats(target, '{"email":"user@example.com","password":"bad"}', 1, 10)


def test_react_prompt_uses_only_complete_references_before_query():
    from eval_target.adapters import RagReactV1Adapter
    a = RagReactV1Adapter()
    valid = "可靠知识片段" * 12
    unmatched = "未注入的参考片段" * 10
    chunks = [{"content": valid}, {"content": unmatched}]
    data = {"prompt": "说明\n" + valid + "\n### Query:\n" + unmatched}
    knowledge, scope = a._knowledge(data, chunks)
    assert knowledge == valid and scope == "prompt_matched"
    assert a._knowledge({"prompt": "no marker " + valid}, chunks)[0] is None
    assert a._knowledge({"knowledge": "原始知识"}, chunks) == ("原始知识", "prompt")


def test_rankings_normalized_for_retrieval_scoring():
    from eval_target.adapters import _rankings
    from eval_core.metrics import retrieval_results
    from eval_core.contracts import ExecutionResult
    rankings = _rankings({"k": 2, "items": [{"chunk_id": "b", "rank": 2}, {"chunk_id": "a", "rank": 1}]})
    result = retrieval_results({"gold_chunk_ids": ["a"]}, ExecutionResult(retrieval_rankings=rankings), ["mrr", "hit_rate_at_k"])
    assert result["mrr"].score == 1.0
    assert result["hit_rate_at_k"].score == 1.0
    assert _rankings(None) is None
    explicit = _rankings({"final": {"executed": True, "available": False, "items": []}})
    assert explicit["final"]["available"] is False
