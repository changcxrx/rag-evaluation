"""Server-side OpenAI-compatible Judge call; plaintext keys never leave the API."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


class JudgeUpstreamError(Exception):
    status_code = 502

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _endpoint(base_url: str) -> str:
    value = base_url.rstrip("/")
    return value if value.endswith("/chat/completions") else f"{value}/chat/completions"


def _content(response: dict[str, Any]) -> str:
    try:
        content = response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise JudgeUpstreamError("judge returned no message content") from exc
    if isinstance(content, list):
        content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return str(content or "")


def _usage(response: dict[str, Any]) -> dict[str, int]:
    raw = response.get("usage") if isinstance(response.get("usage"), dict) else {}
    out = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = raw.get(key)
        if isinstance(value, int) and value >= 0:
            out[key] = value
    return out


def call_judge(*, base_url: str, api_key: str | None, model_name: str,
               prompt: str, schema: dict[str, Any] | None,
               temperature: float = 0.0, timeout: float = 120.0,
               max_tokens: int | None = None) -> dict[str, Any]:
    instructions = (
        "You are an impartial evaluation judge. Answer the user prompt exactly as "
        "requested and return only the requested JSON when a schema is supplied."
    )
    if schema:
        instructions += "\nJSON schema:\n" + json.dumps(schema, ensure_ascii=False)
    payload = {
        "model": model_name,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": prompt},
        ],
    }
    if max_tokens:
        payload["max_tokens"] = max_tokens
    if schema:
        payload["response_format"] = {"type": "json_object"}
    request = urllib.request.Request(
        _endpoint(base_url), data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key or 'EMPTY'}"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        raise JudgeUpstreamError(f"judge HTTP {exc.code}", exc.code) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise JudgeUpstreamError(f"judge unreachable: {type(exc).__name__}") from exc
    try:
        decoded = json.loads(body)
    except (ValueError, TypeError) as exc:
        raise JudgeUpstreamError("judge returned invalid JSON") from exc
    return {"content": _content(decoded), "model": model_name,
            "usage": _usage(decoded)}
