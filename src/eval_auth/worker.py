"""Worker-token authentication for the internal scoring API."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from fastapi import Header, HTTPException

from eval_platform.config import get_settings
from eval_storage.connections import build_mysql_database


@dataclass(frozen=True)
class WorkerIdentity:
    credential_id: str
    workspace_id: str
    name: str


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def require_worker(
    x_eval_worker_token: str | None = Header(default=None, alias="X-Eval-Worker-Token"),
) -> WorkerIdentity:
    if not x_eval_worker_token:
        raise HTTPException(status_code=401, detail={
            "code": "worker_unauthorized", "message": "worker token is required"})
    settings = get_settings()
    database = build_mysql_database(settings)
    try:
        with database.connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id, workspace_id, name FROM eval_worker_credential "
                    "WHERE token_hash = %s AND enabled = 1 LIMIT 1",
                    (_hash(x_eval_worker_token),),
                )
                row = cursor.fetchone()
                if row is None:
                    raise HTTPException(status_code=401, detail={
                        "code": "worker_unauthorized", "message": "worker token is invalid"})
                cursor.execute(
                    "UPDATE eval_worker_credential SET last_seen_at = UTC_TIMESTAMP(3) "
                    "WHERE id = %s", (row[0],),
                )
            connection.commit()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail={
            "code": "worker_auth_unavailable", "message": "worker authentication is unavailable"}) from exc
    return WorkerIdentity(str(row[0]), str(row[1]), str(row[2]))
