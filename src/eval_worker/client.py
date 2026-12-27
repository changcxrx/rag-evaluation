"""Worker-side HTTP client for the internal scoring API."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from eval_platform.config import Settings


class WorkerApiError(Exception):
    pass


class WorkerClient:
    def __init__(self, settings: Settings) -> None:
        self._base = settings.worker_api_base_url.rstrip("/")
        self._token = settings.worker_token_value
        self._worker_id = settings.worker_name
        if not self._token:
            raise WorkerApiError("EVAL_WORKER_TOKEN is required")
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None,
                 timeout: float = 60.0) -> Any:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self._base}{path}", data=data, method=method,
            headers={"Content-Type": "application/json",
                     "X-Eval-Worker-Token": self._token,
                     "X-Eval-Worker-Id": self._worker_id},
        )
        try:
            with self._opener.open(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise WorkerApiError(f"{method} {path} -> HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise WorkerApiError(f"{method} {path} failed: {type(exc).__name__}") from exc
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (ValueError, TypeError) as exc:
            raise WorkerApiError(f"{method} {path} returned invalid JSON") from exc

    def plan(self, run_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/v1/internal/runs/{run_id}/plan")

    def post_results(self, run_id: str, cases: list[dict[str, Any]]) -> dict[str, Any]:
        return self._request("POST", f"/api/v1/internal/runs/{run_id}/results",
                             {"worker_id": self._worker_id, "cases": cases})

    def complete(self, run_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/v1/internal/runs/{run_id}/complete",
                             {"worker_id": self._worker_id})

    def heartbeat(self, run_id: str) -> None:
        self._request("POST", f"/api/v1/internal/runs/{run_id}/heartbeat",
                      {"worker_id": self._worker_id}, timeout=15)

    def batch_status(self, run_id: str, batch_id: str, status: str,
                     error: str | None = None) -> None:
        self._request("POST", f"/api/v1/internal/runs/{run_id}/batches/{batch_id}",
                      {"worker_id": self._worker_id, "status": status, "error": error})

    def judge(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/v1/internal/judge", payload, timeout=180)
