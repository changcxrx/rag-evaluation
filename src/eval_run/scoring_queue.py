"""Enqueue P3.2 scoring work on the existing Redis Streams queue."""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any

from eval_platform.config import Settings
from eval_storage.connections import build_mysql_database
from eval_storage.redis import build_redis_client

logger = logging.getLogger("eval_worker")
SCHEMA_VERSION = 1


def _load(value: Any) -> Any:
    if value is None or isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _batches(settings: Settings, run_id: str, workspace_id: str) -> tuple[list[dict], str]:
    database = build_mysql_database(settings)
    with database.connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT version_id, status, extra FROM eval_run "
                "WHERE id = %s AND workspace_id = %s LIMIT 1",
                (run_id, workspace_id),
            )
            run = cursor.fetchone()
            if run is None:
                raise ValueError("run not found")
            cursor.execute(
                "SELECT id, case_ids FROM eval_run_batch WHERE run_id = %s "
                "AND workspace_id = %s ORDER BY batch_no ASC",
                (run_id, workspace_id),
            )
            batches = [{"batch_id": str(row[0]), "case_ids": _load(row[1]) or []}
                       for row in cursor.fetchall()]
    return batches, str(run[0])


def enqueue_run(settings: Settings, run_id: str, workspace_id: str) -> int:
    """Queue one message per persisted batch; safe to call once after RAG ends."""
    batches, version_id = _batches(settings, run_id, workspace_id)
    client = build_redis_client(settings)
    queued = 0
    try:
        for batch in batches:
            if not batch["case_ids"]:
                continue
            payload = {
                "schema_version": SCHEMA_VERSION, "run_id": run_id,
                "tenant_id": workspace_id, "dataset_version_id": version_id,
                "batch_id": batch["batch_id"], "case_ids": batch["case_ids"],
                "attempt": 0, "trace_id": uuid.uuid4().hex,
                "created_at": int(time.time()),
            }
            client.xadd(settings.eval_queue_stream,
                        {"message": json.dumps(payload, ensure_ascii=False)})
            queued += 1
    finally:
        client.close()
    logger.info("scoring_enqueued", extra={"run_id": run_id, "batches": queued})
    return queued
