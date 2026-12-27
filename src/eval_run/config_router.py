"""Authenticated configuration catalogs and Judge model management."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import pymysql
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status

from eval_auth.dependencies import require_permission
from eval_auth.identity import Identity
from eval_auth.permissions import Permission
from eval_core.metrics import catalog
from eval_platform.config import get_settings
from eval_storage.connections import build_mysql_database
from eval_target.crypto import decrypt_credential, encrypt_credential
from eval_target.errors import TargetError

from .config_schemas import (
    JudgeModelCreateRequest,
    JudgeModelListResponse,
    JudgeModelResponse,
    JudgeModelUpdateRequest,
    JudgeTestResponse,
)
from .errors import (
    InvalidJudgeModel,
    JudgeModelError,
    JudgeModelNameExists,
    JudgeModelNotFound,
)
from .judge_client import JudgeUpstreamError, call_judge

router = APIRouter(prefix="/api/v1", tags=["configuration"])
JUDGE_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
JUDGE_COLUMNS = (
    "id, name, provider, base_url, model_name, params, enabled, "
    "api_key_ciphertext IS NOT NULL AS has_api_key, created_at, updated_at"
)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _meta(request: Request) -> tuple[str | None, str | None]:
    return (
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
    )


def _http_error(exc: Any) -> HTTPException:
    return HTTPException(
        status_code=getattr(exc, "status_code", 400),
        detail={"code": getattr(exc, "code", "judge_model_error"),
                "message": str(exc)},
    )


def _json(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _response(row: dict[str, Any]) -> JudgeModelResponse:
    return JudgeModelResponse(
        judge_model_id=str(row["id"]),
        name=str(row["name"]),
        provider=str(row["provider"]),
        base_url=str(row["base_url"]),
        model_name=str(row["model_name"]),
        enabled=bool(row["enabled"]),
        has_api_key=bool(row["has_api_key"]),
        params=_json(row.get("params")),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


def _select(connection, workspace_id: str, judge_id: str,
            lock: bool = False) -> dict[str, Any]:
    suffix = " FOR UPDATE" if lock else ""
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {JUDGE_COLUMNS} FROM eval_judge_model "
            f"WHERE workspace_id = %s AND id = %s{suffix}",
            (workspace_id, judge_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise JudgeModelNotFound()
        columns = [item[0] for item in cursor.description]
    return dict(zip(columns, row))


def _audit(connection, identity: Identity, action: str, judge_id: str,
           detail: dict[str, Any], now: datetime, ip: str | None,
           user_agent: str | None) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO eval_audit_log
                (workspace_id, actor_id, actor_type, action, resource_type,
                 resource_id, detail, ip, user_agent, created_at)
            VALUES (%s, %s, 'user', %s, 'judge_model', %s, %s, %s, %s, %s)
            """,
            (
                identity.workspace_id,
                identity.user_id,
                action,
                judge_id,
                json.dumps(detail, ensure_ascii=False, separators=(",", ":")),
                ip,
                user_agent,
                now,
            ),
        )


@router.get("/metrics")
def list_metrics(
    identity: Identity = Depends(require_permission(Permission.VIEW)),
) -> dict:
    del identity
    return {"items": catalog()}


@router.get("/judges", response_model=JudgeModelListResponse)
def list_judges(
    query: str | None = Query(default=None, max_length=128),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
) -> JudgeModelListResponse:
    settings = get_settings()
    database = build_mysql_database(settings)
    where = "workspace_id = %s"
    params: list[Any] = [identity.workspace_id]
    if query and query.strip():
        like = f"%{query.strip()}%"
        where += " AND (name LIKE %s OR provider LIKE %s OR model_name LIKE %s OR base_url LIKE %s)"
        params.extend([like, like, like, like])
    with database.connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT {JUDGE_COLUMNS} FROM eval_judge_model "
                f"WHERE {where} ORDER BY enabled DESC, name ASC",
                tuple(params),
            )
            columns = [item[0] for item in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    items = [_response(row) for row in rows]
    return JudgeModelListResponse(items=items, total=len(items))


@router.post("/judges", response_model=JudgeModelResponse,
             status_code=status.HTTP_201_CREATED)
def create_judge(
    payload: JudgeModelCreateRequest,
    request: Request,
    identity: Identity = Depends(require_permission(Permission.CREATE)),
) -> JudgeModelResponse:
    settings = get_settings()
    database = build_mysql_database(settings)
    judge_id = uuid.uuid4().hex
    now = _now()
    ip, user_agent = _meta(request)
    ciphertext = key_id = None
    secret = payload.api_key.get_secret_value().strip() if payload.api_key else ""
    try:
        if secret:
            ciphertext, key_id, _ = encrypt_credential(settings, secret)
    except TargetError as exc:
        raise _http_error(exc) from exc
    with database.connection() as connection:
        connection.begin()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO eval_judge_model
                        (id, workspace_id, name, provider, base_url, model_name,
                         api_key_ciphertext, key_id, params, enabled,
                         created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        judge_id, identity.workspace_id, payload.name,
                        payload.provider, payload.base_url, payload.model_name,
                        ciphertext, key_id,
                        json.dumps(payload.params.model_dump(), ensure_ascii=False),
                        int(payload.enabled), now, now,
                    ),
                )
            _audit(connection, identity, "judge_model.create", judge_id,
                   {"name": payload.name, "provider": payload.provider,
                    "base_url": payload.base_url,
                    "model_name": payload.model_name,
                    "has_api_key": bool(secret)}, now, ip, user_agent)
            connection.commit()
        except pymysql.err.IntegrityError as exc:
            connection.rollback()
            raise _http_error(JudgeModelNameExists()) from exc
        except JudgeModelError as exc:
            connection.rollback()
            raise _http_error(exc) from exc
        except Exception:
            connection.rollback()
            raise
        row = _select(connection, identity.workspace_id, judge_id)
    return _response(row)


@router.patch("/judges/{judge_id}", response_model=JudgeModelResponse)
def update_judge(
    payload: JudgeModelUpdateRequest,
    request: Request,
    judge_id: str = JUDGE_ID,
    identity: Identity = Depends(require_permission(Permission.UPDATE)),
) -> JudgeModelResponse:
    settings = get_settings()
    database = build_mysql_database(settings)
    now = _now()
    ip, user_agent = _meta(request)
    with database.connection() as connection:
        connection.begin()
        try:
            current = _select(connection, identity.workspace_id, judge_id, lock=True)
            updates: dict[str, Any] = {}
            for field in ("name", "provider", "base_url", "model_name", "enabled"):
                if field in payload.model_fields_set:
                    value = getattr(payload, field)
                    if value is None:
                        raise InvalidJudgeModel(f"{field} must not be null")
                    updates[field] = int(value) if field == "enabled" else value
            if "params" in payload.model_fields_set:
                if payload.params is None:
                    raise InvalidJudgeModel("params must not be null")
                updates["params"] = json.dumps(
                    payload.params.model_dump(), ensure_ascii=False)
            secret = ""
            if payload.api_key is not None:
                secret = payload.api_key.get_secret_value().strip()
            if payload.clear_api_key and secret:
                raise InvalidJudgeModel("api_key and clear_api_key are mutually exclusive")
            key_changed = False
            if payload.clear_api_key or payload.api_key is not None:
                if secret:
                    try:
                        ciphertext, key_id, _ = encrypt_credential(settings, secret)
                    except TargetError as exc:
                        raise _http_error(exc) from exc
                    updates["api_key_ciphertext"] = ciphertext
                    updates["key_id"] = key_id
                else:
                    updates["api_key_ciphertext"] = None
                    updates["key_id"] = None
                key_changed = True
            if not updates:
                connection.rollback()
                return _response(current)
            updates["updated_at"] = now
            assignments = ", ".join(f"{key} = %s" for key in updates)
            with connection.cursor() as cursor:
                cursor.execute(
                    f"UPDATE eval_judge_model SET {assignments} "
                    "WHERE workspace_id = %s AND id = %s",
                    tuple(updates.values()) + (identity.workspace_id, judge_id),
                )
            _audit(connection, identity, "judge_model.update", judge_id,
                   {"fields": sorted(updates), "credential_changed": key_changed},
                   now, ip, user_agent)
            connection.commit()
            row = _select(connection, identity.workspace_id, judge_id)
        except pymysql.err.IntegrityError as exc:
            connection.rollback()
            raise _http_error(JudgeModelNameExists()) from exc
        except JudgeModelError as exc:
            connection.rollback()
            raise _http_error(exc) from exc
        except Exception:
            connection.rollback()
            raise
    return _response(row)


@router.delete("/judges/{judge_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_judge(
    request: Request,
    judge_id: str = JUDGE_ID,
    identity: Identity = Depends(require_permission(Permission.DELETE)),
) -> Response:
    database = build_mysql_database(get_settings())
    now = _now()
    ip, user_agent = _meta(request)
    with database.connection() as connection:
        connection.begin()
        try:
            current = _select(connection, identity.workspace_id, judge_id, lock=True)
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM eval_judge_model WHERE workspace_id = %s AND id = %s",
                    (identity.workspace_id, judge_id),
                )
            _audit(connection, identity, "judge_model.delete", judge_id,
                   {"name": current["name"]}, now, ip, user_agent)
            connection.commit()
        except JudgeModelError as exc:
            connection.rollback()
            raise _http_error(exc) from exc
        except Exception:
            connection.rollback()
            raise
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/judges/{judge_id}/test", response_model=JudgeTestResponse)
def test_judge(
    request: Request,
    judge_id: str = JUDGE_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
) -> JudgeTestResponse:
    settings = get_settings()
    database = build_mysql_database(settings)
    ip, user_agent = _meta(request)
    with database.connection() as connection:
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id, name, provider, base_url, model_name, params, enabled, "
                    "api_key_ciphertext FROM eval_judge_model "
                    "WHERE workspace_id = %s AND id = %s",
                    (identity.workspace_id, judge_id),
                )
                row = cursor.fetchone()
                if row is None:
                    raise JudgeModelNotFound()
                columns = [item[0] for item in cursor.description]
                record = dict(zip(columns, row))
        except JudgeModelError as exc:
            raise _http_error(exc) from exc
    if not bool(record["enabled"]):
        raise _http_error(InvalidJudgeModel("judge model is disabled"))
    api_key = None
    if record.get("api_key_ciphertext"):
        try:
            api_key = decrypt_credential(settings, str(record["api_key_ciphertext"]))
        except TargetError as exc:
            raise _http_error(exc) from exc
    params = _json(record.get("params"))
    started = time.perf_counter()
    try:
        result = call_judge(
            base_url=str(record["base_url"]),
            api_key=api_key,
            model_name=str(record["model_name"]),
            prompt="Return exactly the word OK and nothing else.",
            schema=None,
            temperature=float(params.get("temperature") or 0.0),
            timeout=float(params.get("timeout") or 120.0),
            max_tokens=int(params["max_tokens"]) if params.get("max_tokens") else None,
        )
    except JudgeUpstreamError as exc:
        raise HTTPException(status_code=502, detail={
            "code": "judge_test_failed",
            "message": str(exc),
        }) from exc
    latency_ms = int((time.perf_counter() - started) * 1000)
    # A peewee connection wrapper cannot be entered twice in one request; use a
    # fresh handle after the outbound call rather than holding a DB connection open.
    database = build_mysql_database(settings)
    with database.connection() as connection:
        connection.begin()
        _audit(connection, identity, "judge_model.test", judge_id,
               {"ok": True, "latency_ms": latency_ms}, _now(), ip, user_agent)
        connection.commit()
    return JudgeTestResponse(
        ok=True,
        model=str(result.get("model") or record["model_name"]),
        content=str(result.get("content") or "")[:200],
        usage=result.get("usage") or {},
        latency_ms=latency_ms,
    )
