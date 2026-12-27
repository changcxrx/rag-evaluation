"""Versioned Redis Streams message contract for P3.2 scoring tasks."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping

SCHEMA_VERSION = 1
SUPPORTED_MAJOR = frozenset({1})
REQUIRED_FIELDS = ("schema_version", "run_id", "dataset_version_id", "batch_id",
                   "case_ids", "attempt", "trace_id", "created_at")


class ProtocolError(Exception):
    """Malformed message: acknowledged and moved to the dead-letter stream."""


def _major(value: Any) -> int:
    try:
        return int(str(value).split(".")[0])
    except (TypeError, ValueError):
        raise ProtocolError(f"invalid schema_version {value!r}") from None


@dataclass(frozen=True)
class TaskMessage:
    run_id: str
    tenant_id: str
    dataset_version_id: str
    batch_id: str
    case_ids: tuple[str, ...]
    attempt: int
    trace_id: str
    created_at: int

    @classmethod
    def from_stream_fields(cls, fields: Mapping[str, Any]) -> "TaskMessage":
        raw = fields.get("message")
        if raw is None:
            raise ProtocolError("stream entry has no 'message' field")
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise ProtocolError(f"message is not valid JSON: {exc}") from None
        if not isinstance(payload, Mapping):
            raise ProtocolError("message payload must be an object")
        missing = [key for key in REQUIRED_FIELDS if key not in payload]
        if missing:
            raise ProtocolError(f"missing field(s): {missing}")
        if _major(payload["schema_version"]) not in SUPPORTED_MAJOR:
            raise ProtocolError("unsupported schema_version")
        cases = payload["case_ids"]
        if not isinstance(cases, (list, tuple)) or not cases:
            raise ProtocolError("case_ids must be a non-empty array")
        if not all(isinstance(item, str) and item for item in cases):
            raise ProtocolError("case_ids must contain non-empty strings")
        for key in ("run_id", "dataset_version_id", "batch_id", "trace_id"):
            if not isinstance(payload[key], str) or not payload[key]:
                raise ProtocolError(f"{key} must be a non-empty string")
        if not isinstance(payload["attempt"], int) or payload["attempt"] < 0:
            raise ProtocolError("attempt must be a non-negative integer")
        return cls(run_id=payload["run_id"], tenant_id=str(payload.get("tenant_id") or ""),
                   dataset_version_id=payload["dataset_version_id"],
                   batch_id=payload["batch_id"], case_ids=tuple(cases),
                   attempt=payload["attempt"], trace_id=payload["trace_id"],
                   created_at=int(payload["created_at"]))
