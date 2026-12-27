"""DeepEval judge backed by the platform worker API (no plaintext key here)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any

_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _strip_fence(text: str) -> str:
    return _CODE_FENCE.sub("", (text or "").strip()).strip()


def _parse(text: str, schema: Any) -> Any:
    if schema is None:
        return text
    body = _strip_fence(text)
    try:
        return schema.model_validate(json.loads(body))
    except (ValueError, TypeError, json.JSONDecodeError):
        return text


class WorkerJudge:
    """Minimal ``DeepEvalBaseLLM`` implementation using a worker HTTP callback."""

    def __init__(self, client: Any, judge_model_id: str, model_name: str,
                 temperature: float = 0.0) -> None:
        self._client = client
        self._judge_model_id = judge_model_id
        self._model_name = model_name
        self._temperature = temperature
        self.metric_prompts: list[str] = []
        self._calls = 0
        self._usage: dict[str, int] = {}

    def load_model(self, *args: Any, **kwargs: Any) -> "WorkerJudge":
        return self

    def get_model_name(self, *args: Any, **kwargs: Any) -> str:
        return self._model_name

    def supports_json_mode(self) -> bool:
        return True

    def supports_structured_outputs(self) -> bool:
        return True

    def begin_metric(self) -> None:
        self.metric_prompts = []
        self._calls = 0
        self._usage = {}

    def metric_telemetry(self) -> dict[str, Any]:
        return {"token_usage": dict(self._usage), "judge_calls": self._calls,
                "judge_reported_model": self._model_name}

    def _record(self, prompt: str, usage: dict[str, Any] | None) -> None:
        self.metric_prompts.append(prompt)
        self._calls += 1
        for key, value in (usage or {}).items():
            if isinstance(value, (int, float)):
                self._usage[str(key)] = self._usage.get(str(key), 0) + int(value)

    def _request(self, prompt: str, schema: Any) -> str:
        prompt = (prompt + "\n\n语言要求：所有面向用户的理由、解释和分析文字必须使用简体中文；"
                  "保留 JSON 键名、枚举值、分数、专有名词和引用原文，严格遵守原有输出格式。")
        payload = {"judge_model_id": self._judge_model_id,
                   "temperature": self._temperature, "prompt": prompt}
        if schema is not None:
            payload["json_schema"] = schema.model_json_schema()
        response = self._client.judge(payload)
        self._record(prompt, response.get("usage"))
        return str(response.get("content") or "")

    def generate(self, prompt: str, schema: Any = None, **kwargs: Any) -> Any:
        return _parse(self._request(prompt, schema), schema)

    async def a_generate(self, prompt: str, schema: Any = None, **kwargs: Any) -> Any:
        return await asyncio.to_thread(self.generate, prompt, schema)

    def prompt_fingerprint(self) -> str | None:
        if not self.metric_prompts:
            return None
        digest = hashlib.sha256("\n\n".join(self.metric_prompts).encode("utf-8")).hexdigest()
        return f"sha256:{digest}"


try:  # DeepEval is installed only in the worker image.
    from deepeval.models import DeepEvalBaseLLM as _Base

    class JudgeModel(WorkerJudge, _Base):
        def __init__(self, client: Any, judge_model_id: str, model_name: str,
                     temperature: float = 0.0) -> None:
            WorkerJudge.__init__(self, client, judge_model_id, model_name, temperature)
            _Base.__init__(self, model=model_name)

except ImportError:  # pragma: no cover - API image and unit tests
    JudgeModel = WorkerJudge  # type: ignore[misc,assignment]
