"""Target adapter protocol and the legacy Go Chat adapter."""

from __future__ import annotations

import re
import base64
import json
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding
import time
from typing import Any, Protocol

from .client import TargetHttpClient
from .errors import (
    TargetAuthFailed,
    TargetCapabilityUnsupported,
    TargetEmptyAnswer,
    TargetHttpError,
    TargetUpstreamError,
    UnsupportedContract,
)
from .models import ExecuteRequest, ExecuteResult, ProbeResult, Target

LEGACY_ADAPTER = "legacy_go_chat"
LEGACY_CONTRACT = "legacy"
_HEX = re.compile(r"^[0-9a-f]{7,64}$", re.IGNORECASE)


class TargetAdapter(Protocol):
    def probe(self, target: Target, token: str) -> ProbeResult: ...
    def list_chats(self, target: Target, token: str, page: int, page_size: int) -> dict[str, Any]: ...
    def get_chat(self, target: Target, token: str, chat_id: str) -> dict[str, Any]: ...
    def list_kbs(self, target: Target, token: str, page: int, page_size: int) -> dict[str, Any]: ...
    def get_kb(self, target: Target, token: str, kb_id: str) -> dict[str, Any]: ...
    def execute(self, target: Target, token: str, request: ExecuteRequest) -> ExecuteResult: ...


class LegacyGoChatAdapter:
    """Adapter for the legacy /api/v1/chat/completions API."""

    def _client(self, target: Target) -> TargetHttpClient:
        return TargetHttpClient(
            target.base_url, target.verify_tls, target.timeout_ms / 1000
        )

    def probe(self, target: Target, token: str) -> ProbeResult:
        client = self._client(target)
        version = client.request("GET", "/api/v1/system/version", token)
        version_info = _version_info(version.payload)
        new_api = client.request("GET", "/api/v1/eval-target/version", token)
        if new_api.status == 200:
            raise UnsupportedContract("eval-target v1 is not enabled in this phase")
        chats = client.request("GET", "/api/v1/chats?page=1&page_size=1", token)
        datasets = client.request("GET", "/api/v1/datasets?page=1&page_size=1", token)
        if chats.status in (401, 403) or datasets.status in (401, 403):
            raise TargetAuthFailed()
        ok = chats.status == 200 and datasets.status == 200
        error = None if ok else f"chats={chats.status} datasets={datasets.status}"
        return ProbeResult(
            adapter_name=LEGACY_ADAPTER,
            contract_version=LEGACY_CONTRACT,
            health_status="ok" if ok else "degraded",
            product_version=version_info.get("product_version"),
            build_version=version_info.get("build_version"),
            git_commit=version_info.get("git_commit"),
            capabilities=_capabilities(),
            error=error,
        )

    def list_chats(self, target: Target, token: str, page: int, page_size: int) -> dict[str, Any]:
        response = self._client(target).request(
            "GET", f"/api/v1/chats?page={page}&page_size={page_size}", token
        )
        data = _success_data(response, auth_statuses=(401, 403))
        items = data.get("chats", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise TargetUpstreamError("chats response is not a list")
        return {"items": [_chat_summary(item) for item in items if isinstance(item, dict)],
                "total": data.get("total") if isinstance(data, dict) else len(items)}

    def get_chat(self, target: Target, token: str, chat_id: str) -> dict[str, Any]:
        response = self._client(target).request(
            "GET", f"/api/v1/chats/{chat_id}", token
        )
        data = _success_data(response, auth_statuses=(401, 403))
        if not isinstance(data, dict):
            raise TargetUpstreamError("chat detail is not an object")
        return _chat_detail(data)

    def list_kbs(self, target: Target, token: str, page: int, page_size: int) -> dict[str, Any]:
        response = self._client(target).request(
            "GET", f"/api/v1/datasets?page={page}&page_size={page_size}", token
        )
        data = _success_data(response, auth_statuses=(401, 403))
        items = data if isinstance(data, list) else data.get("items", [])
        if not isinstance(items, list):
            raise TargetUpstreamError("datasets response is not a list")
        return {"items": [_kb_summary(item) for item in items if isinstance(item, dict)],
                "total": len(items)}

    def get_kb(self, target: Target, token: str, kb_id: str) -> dict[str, Any]:
        response = self._client(target).request(
            "GET", f"/api/v1/datasets/{kb_id}", token
        )
        data = _success_data(response, auth_statuses=(401, 403))
        if not isinstance(data, dict):
            raise TargetUpstreamError("dataset detail is not an object")
        return _kb_detail(data)

    def _knowledge(self, data: dict[str, Any], chunks: list[dict[str, Any]]) -> tuple[str | None, str]:
        value = data.get("knowledge")
        if isinstance(value, str) and value.strip():
            return value, "prompt"
        return None, "retrieved" if chunks else "none"

    def execute(self, target: Target, token: str, request: ExecuteRequest) -> ExecuteResult:
        started = time.perf_counter()
        timeout_ms = min(request.timeout_ms or target.timeout_ms, target.timeout_ms)
        body = {
            "chat_id": request.chat_id,
            "session_id": "",
            "question": request.question,
            "stream": False,
            "store_history": False,
            "pass_all_history_messages": True,
            "include_evidence": request.include_evidence,
        }
        response = self._client(target).request(
            "POST", "/api/v1/chat/completions", token, body, timeout_ms / 1000
        )
        data = _success_data(response, auth_statuses=(401, 403))
        if not isinstance(data, dict):
            raise TargetUpstreamError("chat completion data is not an object")
        answer = data.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            raise TargetEmptyAnswer()
        if answer.lstrip().startswith("**ERROR**"):
            raise TargetUpstreamError(answer[:512])
        chunks = _reference_chunks(data.get("reference"))
        knowledge, scope = self._knowledge(data, chunks)
        rankings = _rankings(data.get("retrieval_rankings"))
        usage = _usage(data)
        used = []
        if chunks:
            used.append("retrieval_context")
        if knowledge:
            used.append("prompt_matched_reference" if scope == "prompt_matched" else "prompt_context")
        if rankings:
            used.append("retrieval_rankings")
        used.append("latency")
        return ExecuteResult(
            request_id=request.request_id,
            answer=answer,
            reference_chunks=chunks,
            knowledge=knowledge,
            retrieval_rankings=rankings,
            token_usage=usage,
            latency_ms=int(round((time.perf_counter() - started) * 1000)),
            context_scope=scope,
            target_version=_target_version(target),
            capabilities_used=used,
            trace_id=data.get("trace_id") if isinstance(data.get("trace_id"), str) else None,
        )


class RagReactV1Adapter(LegacyGoChatAdapter):
    """Adapter for the observed RAG React Go API; credentials are encrypted by TargetService."""
    PUBLIC_KEY = '-----BEGIN PUBLIC KEY-----MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEArq9XTUSeYr2+N1h3Afl/z8Dse/2yD0ZGrKwx+EEEcdsBLca9Ynmx3nIB5obmLlSfmskLpBo0UACBmB5rEjBp2Q2f3AG3Hjd4B+gNCG6BDaawuDlgANIhGnaTLrIqWrrcm4EMzJOnAOI1fgzJRsOOUEfaS318Eq9OVO3apEyCCt0lOQK6PuksduOjVxtltDav+guVAA068NrPYmRNabVKRNLJpL8w4D44sfth5RvZ3q9t+6RTArpEtc5sh5ChzvqPOzKGMXW83C95TxmXqpbK6olN4RevSfVjEAgCydH6HN6OhtOQEcnrU97r9H0iZOWwbw3pVrZiUkuRD1R56Wzs2wIDAQAB-----END PUBLIC KEY-----'

    def _session(self, target: Target, credential: str) -> str:
        if target.auth_type != "username_password":
            return credential
        try:
            account = json.loads(credential)
            email, password = account["email"], account["password"]
            if not isinstance(email, str) or not email.strip() or not isinstance(password, str) or not password:
                raise ValueError()
            key_data = self.PUBLIC_KEY.replace("-----BEGIN PUBLIC KEY-----", "").replace("-----END PUBLIC KEY-----", "")
            key = serialization.load_der_public_key(base64.b64decode(key_data))
            encrypted = base64.b64encode(key.encrypt(base64.b64encode(password.encode()), padding.PKCS1v15())).decode()
        except (ValueError, TypeError, KeyError):
            raise TargetAuthFailed("invalid account credentials") from None
        response = self._client(target).request("POST", "/api/v1/auth/login", body={"email": email, "password": encrypted})
        if response.status != 200 or not isinstance(response.payload, dict) or str(response.payload.get("code")) != "0" or not response.authorization:
            raise TargetAuthFailed()
        return re.sub(r"^Bearer\s+", "", response.authorization, flags=re.IGNORECASE)

    def probe(self, target, token):
        result = super().probe(target, self._session(target, token))
        return ProbeResult(adapter_name="rag_react_v1", contract_version="rag_react_v1", health_status=result.health_status,
            product_version=result.product_version, build_version=result.build_version, git_commit=result.git_commit,
            capabilities=_react_capabilities(), error=result.error)

    def list_chats(self, target, token, page, page_size):
        return super().list_chats(target, self._session(target, token), page, page_size)

    def get_chat(self, target, token, chat_id):
        return super().get_chat(target, self._session(target, token), chat_id)

    def list_kbs(self, target, token, page, page_size):
        return super().list_kbs(target, self._session(target, token), page, page_size)

    def get_kb(self, target, token, kb_id):
        return super().get_kb(target, self._session(target, token), kb_id)

    def _knowledge(self, data, chunks):
        knowledge, scope = super()._knowledge(data, chunks)
        if knowledge:
            return knowledge, scope
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or "### Query:" not in prompt:
            return None, scope
        # The target's prompt contains diagnostic text after this marker. Only
        # retain complete reference texts found before it, never the question
        # or arbitrary instructions; this is a partial, unverified proxy.
        system_part = prompt.rsplit("### Query:", 1)[0]
        normalized_prompt = re.sub(r"\s+", "", system_part)
        matched = []
        for chunk in chunks:
            content = chunk.get("content")
            if not isinstance(content, str):
                continue
            normalized = re.sub(r"\s+", "", content)
            if len(normalized) >= 40 and normalized in normalized_prompt:
                matched.append(content)
        return ("\n\n".join(matched), "prompt_matched") if matched else (None, scope)

    def execute(self, target, token, request):
        return super().execute(target, self._session(target, token), request)


def _react_capabilities():
    capabilities = _capabilities()
    capabilities["prompt_context"] = {"supported": False, "reason": "目标未提供已确认的独立 knowledge；匹配片段仅供排查，不作为正式忠实度依据"}
    capabilities["retrieval_rankings"] = {"supported": False, "reason": "实测接口未返回该字段"}
    return capabilities


ADAPTER_CATALOG = {
    "rag_react_v1": {
        "name": "rag_react_v1", "display_name": "RAG React v1",
        "description": "适配已验证的 RAG React Go 服务。", "contract_version": "rag_react_v1",
        "auth_types": ["username_password", "legacy_api_token"],
        "requirements": "支持账号密码登录或兼容 Bearer Token；目标需提供助手、知识库和 Chat Completions 接口。",
        "capabilities": lambda: _react_capabilities(),
    },
    LEGACY_ADAPTER: {
        "name": LEGACY_ADAPTER,
        "display_name": "Legacy Go Chat",
        "description": "连接兼容 Go Chat 接口的 RAG 服务。",
        "contract_version": LEGACY_CONTRACT,
        "auth_types": ["legacy_api_token", "service_token"],
        "requirements": "目标需提供助手、知识库目录及 Chat Completions 接口，并使用 Bearer Token。",
        "capabilities": lambda: _capabilities(),
    },
}


class AdapterRegistry:
    def resolve(self, target: Target) -> TargetAdapter:
        name = target.adapter_name
        if name == "rag_react_v1":
            return RagReactV1Adapter()
        if name in (None, "", LEGACY_ADAPTER, "legacy"):
            return LegacyGoChatAdapter()
        raise UnsupportedContract(f"unknown adapter: {name}")


def _success_data(response, auth_statuses: tuple[int, ...]) -> Any:
    if response.status in auth_statuses:
        raise TargetAuthFailed()
    if response.status != 200:
        raise TargetHttpError(response.status)
    if not isinstance(response.payload, dict):
        raise TargetUpstreamError("target envelope is not an object")
    if str(response.payload.get("code")) != "0":
        raise TargetUpstreamError(str(response.payload.get("message") or "target error"))
    return response.payload.get("data")


def _version_info(payload: Any) -> dict[str, str | None]:
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data")
    if isinstance(data, dict):
        return {
            "product_version": _text(data.get("product_version")),
            "build_version": _text(data.get("build_version")),
            "git_commit": _text(data.get("git_commit")),
        }
    value = _text(data)
    return {
        "product_version": None,
        "build_version": value,
        "git_commit": value if value and _HEX.match(value) else None,
    }


def _capabilities() -> dict[str, Any]:
    return {
        "execute": {"supported": True},
        "retrieval_context": {"supported": True},
        "prompt_context": {"supported": True, "reason": "legacy include_evidence"},
        "retrieval_rankings": {"supported": True, "reason": "legacy include_evidence"},
        "token_usage": {"supported": False, "reason": "legacy response does not expose usage"},
        "latency": {"supported": True, "source": "platform_timer"},
        "idempotency": {"supported": False},
        "chat_snapshot": {"supported": True},
        "kb_version": {"supported": False},
        "chunk_lookup": {"supported": False},
    }


def _chat_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "chat_id": _text(item.get("id") or item.get("chat_id")),
        "name": _text(item.get("name")),
        "description": _text(item.get("description")),
        "dataset_ids": item.get("dataset_ids") or [],
        "kb_ids": item.get("kb_ids") or [],
        "kb_names": item.get("kb_names") or [],
        "updated_at": _text(item.get("update_time") or item.get("update_date")),
    }


def _chat_detail(item: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id", "name", "description", "dataset_ids", "kb_names", "language",
        "llm_id", "prompt_type", "prompt_config", "top_k", "top_n",
        "similarity_threshold", "vector_similarity_weight", "do_refer",
        "rerank_id", "create_time", "update_time",
    )
    return {key: item.get(key) for key in keys if key in item}


def _kb_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "kb_id": _text(item.get("id") or item.get("kb_id")),
        "name": _text(item.get("name")),
        "description": _text(item.get("description")),
        "document_count": item.get("document_count") or item.get("doc_num"),
        "chunk_count": item.get("chunk_count") or item.get("chunk_num"),
        "language": item.get("language"),
        "embedding_model": item.get("embedding_model"),
    }


def _kb_detail(item: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id", "name", "description", "language", "embedding_model",
        "chunk_method", "parser_config", "document_count", "chunk_count",
        "create_time", "update_time",
    )
    return {key: item.get(key) for key in keys if key in item}


def _reference_chunks(reference: Any) -> list[dict[str, Any]]:
    if not isinstance(reference, dict):
        return []
    raw = reference.get("chunks")
    if not isinstance(raw, list):
        return []
    return [_chunk(item) for item in raw if isinstance(item, dict)]


def _chunk(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "chunk_id": _text(item.get("id") or item.get("chunk_id")),
        "content": _text(item.get("content") or item.get("content_with_weight")),
        "document_id": _text(item.get("document_id")),
        "document_name": _text(item.get("document_name")),
        "dataset_id": _text(item.get("dataset_id")),
        "positions": item.get("positions"),
        "url": item.get("url"),
        "similarity": item.get("similarity"),
        "vector_similarity": item.get("vector_similarity"),
        "term_similarity": item.get("term_similarity"),
        "row_id": item.get("row_id"),
        "doc_type": item.get("doc_type"),
        "document_metadata": item.get("document_metadata"),
    }


def _rankings(raw: Any) -> dict[str, Any] | None:
    """Normalize explicit final rankings for scoring without using citation order."""
    if isinstance(raw, list):
        raw = {"items": raw}
    if not isinstance(raw, dict):
        return None
    final = raw.get("final")
    if not isinstance(final, dict):
        if not isinstance(raw.get("items"), list):
            return None
        final = {"items": raw["items"]}
    final = dict(final)
    items = final.get("items")
    if isinstance(items, list):
        if all(isinstance(item, dict) and isinstance(item.get("rank"), (int, float)) and not isinstance(item.get("rank"), bool) for item in items):
            items = sorted(items, key=lambda item: item["rank"])
        final["items"] = items
        final.setdefault("executed", True)
        final.setdefault("available", True)
    else:
        items = []
    return {**raw, "k": raw.get("k", len(items)), "items": items, "final": final}


def _usage(data: dict[str, Any]) -> dict[str, Any] | None:
    for key in ("token_usage", "usage"):
        value = data.get(key)
        if isinstance(value, dict):
            return value
    return None


def _target_version(target: Target) -> dict[str, Any]:
    return {
        "product_version": target.product_version,
        "build_version": target.build_version,
        "git_commit": target.git_commit,
        "api_contract_version": target.contract_version or LEGACY_CONTRACT,
    }


def _text(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)
