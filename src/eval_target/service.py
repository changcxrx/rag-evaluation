"""Workspace-scoped Target CRUD, credential storage, probes and debug execution."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse, urlunparse

import pymysql

from eval_auth.identity import Identity
from eval_auth.permissions import WorkspaceAccessDenied
from eval_platform.config import Settings
from eval_storage.connections import build_mysql_database

from .adapters import ADAPTER_CATALOG, AdapterRegistry, LEGACY_ADAPTER, TargetAdapter
from .crypto import decrypt_credential, encrypt_credential
from .errors import (
    InvalidTarget,
    TargetCredentialMissing,
    TargetError,
    TargetNameExists,
    TargetNotFound,
)
from .models import ExecuteRequest, ExecuteResult, ProbeResult, Target, TargetPage

TARGET_COLUMNS = """
    t.id, t.workspace_id, t.name, t.description, t.base_url, t.adapter_name,
    t.auth_type, t.contract_version, t.enabled, t.verify_tls, t.timeout_ms,
    t.max_concurrency, t.health_status, t.last_probe_at, t.last_probe_error,
    t.product_version, t.build_version, t.git_commit, t.capabilities_json,
    t.created_by, t.created_at, t.updated_at,
    c.fingerprint AS credential_fingerprint
"""

AUTH_TYPES = {"service_token", "legacy_api_token", "username_password"}
ADAPTERS = set(ADAPTER_CATALOG) | {"legacy"}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _json_or_none(value: str | None) -> dict[str, Any] | None:
    if value is None:
        return None
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


@dataclass(frozen=True)
class TargetContext:
    target: Target
    token: str


class TargetService:
    def __init__(self, settings: Settings, registry: AdapterRegistry | None = None) -> None:
        self.settings = settings
        self.registry = registry or AdapterRegistry()

    def _db(self):
        return build_mysql_database(self.settings)

    @staticmethod
    def _fetchone(connection, sql: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            columns = [description[0] for description in cursor.description]
            row = cursor.fetchone()
        return dict(zip(columns, row)) if row else None

    @staticmethod
    def _fetchall(connection, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            columns = [description[0] for description in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    @staticmethod
    def _target_from_row(row: dict[str, Any]) -> Target:
        return Target(
            target_id=str(row["id"]),
            workspace_id=str(row["workspace_id"]),
            name=str(row["name"]),
            description=row["description"],
            base_url=str(row["base_url"]),
            adapter_name=row["adapter_name"],
            auth_type=str(row["auth_type"]),
            contract_version=row["contract_version"],
            enabled=bool(row["enabled"]),
            verify_tls=bool(row["verify_tls"]),
            timeout_ms=int(row["timeout_ms"]),
            max_concurrency=int(row["max_concurrency"]),
            health_status=str(row["health_status"]),
            last_probe_at=row["last_probe_at"],
            last_probe_error=row["last_probe_error"],
            product_version=row["product_version"],
            build_version=row["build_version"],
            git_commit=row["git_commit"],
            capabilities=_json_or_none(row["capabilities_json"]),
            credential_fingerprint=row.get("credential_fingerprint"),
            created_by=str(row["created_by"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _workspace(self, connection, workspace_id: str) -> None:
        row = self._fetchone(
            connection,
            "SELECT id FROM workspace WHERE id = %s AND status = 1 LIMIT 1",
            (workspace_id,),
        )
        if row is None:
            raise WorkspaceAccessDenied()

    def _select(self, connection, target_id: str, workspace_id: str,
                lock: bool = False) -> Target:
        suffix = " FOR UPDATE" if lock else ""
        row = self._fetchone(
            connection,
            f"SELECT {TARGET_COLUMNS} FROM eval_target t "
            "LEFT JOIN eval_target_credential c "
            "ON c.target_id = t.id AND c.credential_type = t.auth_type "
            "WHERE t.workspace_id = %s AND t.id = %s" + suffix,
            (workspace_id, target_id),
        )
        if row is None:
            raise TargetNotFound()
        return self._target_from_row(row)

    @staticmethod
    def _audit(connection, identity: Identity, action: str, target_id: str,
               detail: dict[str, Any], now: datetime, ip: str | None,
               user_agent: str | None) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO eval_audit_log
                    (workspace_id, actor_id, actor_type, action, resource_type,
                     resource_id, target_id, detail, ip, user_agent, created_at)
                VALUES (%s, %s, 'user', %s, 'eval_target', %s, %s, %s, %s, %s, %s)
                """,
                (
                    identity.workspace_id, identity.user_id, action, target_id,
                    target_id,
                    json.dumps(detail, ensure_ascii=False, separators=(",", ":")),
                    (ip or "")[:64] or None, (user_agent or "")[:255] or None, now,
                ),
            )

    @staticmethod
    def _name(value: str) -> str:
        name = (value or "").strip()
        if not 1 <= len(name) <= 128:
            raise InvalidTarget("name must be 1-128 characters")
        return name

    @staticmethod
    def _description(value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if len(text) > 512:
            raise InvalidTarget("description must be at most 512 characters")
        return text or None

    @staticmethod
    def _base_url(value: str) -> str:
        parsed = urlparse((value or "").strip())
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise InvalidTarget("base_url must be an http(s) URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise InvalidTarget("base_url must not contain userinfo, query or fragment")
        path = parsed.path.rstrip("/")
        return urlunparse((parsed.scheme, parsed.netloc, path, "", "", ""))

    @staticmethod
    def _options(auth_type: str, adapter_name: str | None, timeout_ms: int,
                 max_concurrency: int) -> None:
        if auth_type not in AUTH_TYPES:
            raise InvalidTarget(f"auth_type must be one of {sorted(AUTH_TYPES)}")
        if auth_type == "username_password" and adapter_name != "rag_react_v1":
            raise InvalidTarget("username_password requires rag_react_v1")
        if adapter_name and adapter_name not in ADAPTERS:
            raise InvalidTarget(f"adapter_name must be one of {sorted(ADAPTERS)}")
        if not 1000 <= timeout_ms <= 120000:
            raise InvalidTarget("timeout_ms must be 1000-120000")
        if not 1 <= max_concurrency <= 64:
            raise InvalidTarget("max_concurrency must be 1-64")

    def list_targets(self, identity: Identity, page: int, page_size: int,
                     query: str | None = None) -> TargetPage:
        conditions = ["t.workspace_id = %s"]
        params: list[Any] = [identity.workspace_id]
        if query:
            conditions.append("(t.name LIKE %s OR t.base_url LIKE %s)")
            like = f"%{query.strip()}%"
            params.extend([like, like])
        where = " AND ".join(conditions)
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            total = self._fetchone(
                connection,
                f"SELECT COUNT(*) AS total FROM eval_target t WHERE {where}",
                tuple(params),
            )["total"]
            rows = self._fetchall(
                connection,
                f"SELECT {TARGET_COLUMNS} FROM eval_target t "
                "LEFT JOIN eval_target_credential c "
                "ON c.target_id = t.id AND c.credential_type = t.auth_type "
                f"WHERE {where} ORDER BY t.created_at DESC LIMIT %s OFFSET %s",
                tuple(params + [page_size, (page - 1) * page_size]),
            )
        return TargetPage(
            items=[self._target_from_row(row) for row in rows],
            page=page,
            page_size=page_size,
            total=int(total),
            pages=(int(total) + page_size - 1) // page_size,
        )

    def create_target(self, identity: Identity, name: str, description: str | None,
                      base_url: str, auth_type: str, token: str,
                      adapter_name: str | None, verify_tls: bool, timeout_ms: int,
                      max_concurrency: int, ip: str | None,
                      user_agent: str | None) -> Target:
        values = {
            "name": self._name(name),
            "description": self._description(description),
            "base_url": self._base_url(base_url),
            "auth_type": auth_type,
            "adapter_name": adapter_name,
            "timeout_ms": timeout_ms,
            "max_concurrency": max_concurrency,
        }
        self._options(auth_type, adapter_name, timeout_ms, max_concurrency)
        ciphertext, key_id, fingerprint = encrypt_credential(self.settings, token)
        target_id = uuid.uuid4().hex
        now = _now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._workspace(connection, identity.workspace_id)
                self._insert_target(connection, identity, target_id, values,
                                    verify_tls, now)
                self._insert_credential(connection, target_id, auth_type, ciphertext,
                                        key_id, fingerprint, now)
                self._audit(connection, identity, "target.create", target_id,
                            {"name": values["name"], "base_url": values["base_url"],
                             "fingerprint": fingerprint}, now, ip, user_agent)
                connection.commit()
            except pymysql.err.IntegrityError as exc:
                connection.rollback()
                raise TargetNameExists() from exc
            except Exception:
                connection.rollback()
                raise
            return self._select(connection, target_id, identity.workspace_id)

    def _insert_target(self, connection, identity: Identity, target_id: str,
                       values: dict[str, Any], verify_tls: bool, now: datetime) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO eval_target
                    (id, workspace_id, name, description, base_url, adapter_name,
                     auth_type, enabled, verify_tls, timeout_ms, max_concurrency,
                     health_status, created_by, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s, %s, %s, 'unknown', %s, %s, %s)
                """,
                (
                    target_id, identity.workspace_id, values["name"],
                    values["description"], values["base_url"],
                    values["adapter_name"], values["auth_type"], int(verify_tls),
                    values["timeout_ms"], values["max_concurrency"],
                    identity.user_id, now, now,
                ),
            )

    @staticmethod
    def _insert_credential(connection, target_id: str, auth_type: str,
                           ciphertext: str, key_id: str, fingerprint: str,
                           now: datetime) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO eval_target_credential
                    (id, target_id, credential_type, ciphertext, key_id,
                     fingerprint, rotated_at, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (uuid.uuid4().hex, target_id, auth_type, ciphertext, key_id,
                 fingerprint, now, now),
            )

    def get_target(self, identity: Identity, target_id: str) -> Target:
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            return self._select(connection, target_id, identity.workspace_id)

    def update_target(self, identity: Identity, target_id: str,
                      changes: dict[str, Any], ip: str | None,
                      user_agent: str | None) -> Target:
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._workspace(connection, identity.workspace_id)
                current = self._select(connection, target_id, identity.workspace_id,
                                       lock=True)
                clean = self._clean_changes(changes)
                now = _now()
                self._apply_changes(connection, target_id, current, clean, now)
                self._audit(connection, identity, "target.update", target_id,
                            {"fields": sorted(clean)}, now, ip, user_agent)
                connection.commit()
                return self._select(connection, target_id, identity.workspace_id)
            except pymysql.err.IntegrityError as exc:
                connection.rollback()
                raise TargetNameExists() from exc
            except Exception:
                connection.rollback()
                raise

    def _clean_changes(self, changes: dict[str, Any]) -> dict[str, Any]:
        clean = dict(changes)
        if "name" in clean:
            clean["name"] = self._name(clean["name"])
        if "description" in clean:
            clean["description"] = self._description(clean["description"])
        if "base_url" in clean:
            clean["base_url"] = self._base_url(clean["base_url"])
        auth = clean.get("auth_type", "service_token")
        adapter = clean.get("adapter_name")
        timeout = clean.get("timeout_ms", self.settings.target_default_timeout_ms)
        concurrency = clean.get("max_concurrency", 4)
        if any(key in clean for key in ("auth_type", "adapter_name",
                                        "timeout_ms", "max_concurrency")):
            self._options(auth, adapter, timeout, concurrency)
        return clean

    @staticmethod
    def _apply_changes(connection, target_id: str, current: Target,
                       clean: dict[str, Any], now: datetime) -> None:
        if not clean:
            return
        if clean.get("auth_type") and clean["auth_type"] != current.auth_type:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE eval_target_credential SET credential_type = %s "
                    "WHERE target_id = %s AND credential_type = %s",
                    (clean["auth_type"], target_id, current.auth_type),
                )
        assignments = ", ".join(f"{key} = %s" for key in clean)
        values = [int(value) if isinstance(value, bool) else value
                  for value in clean.values()]
        reset = any(key in clean for key in ("base_url", "auth_type", "adapter_name"))
        if reset:
            assignments += (", health_status = 'unknown', last_probe_at = NULL, "
                            "last_probe_error = NULL, contract_version = NULL, "
                            "product_version = NULL, build_version = NULL, "
                            "git_commit = NULL, capabilities_json = NULL")
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE eval_target SET {assignments}, updated_at = %s "
                "WHERE id = %s AND workspace_id = %s",
                tuple(values + [now, target_id, current.workspace_id]),
            )

    def rotate_credential(self, identity: Identity, target_id: str, token: str,
                          ip: str | None, user_agent: str | None) -> Target:
        ciphertext, key_id, fingerprint = encrypt_credential(self.settings, token)
        now = _now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._workspace(connection, identity.workspace_id)
                target = self._select(connection, target_id, identity.workspace_id,
                                      lock=True)
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO eval_target_credential
                            (id, target_id, credential_type, ciphertext, key_id,
                             fingerprint, rotated_at, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE ciphertext = VALUES(ciphertext),
                            key_id = VALUES(key_id), fingerprint = VALUES(fingerprint),
                            rotated_at = VALUES(rotated_at)
                        """,
                        (uuid.uuid4().hex, target_id, target.auth_type, ciphertext,
                         key_id, fingerprint, now, now),
                    )
                self._audit(connection, identity, "target.credential.rotate",
                            target_id, {"fingerprint": fingerprint}, now, ip, user_agent)
                connection.commit()
                return self._select(connection, target_id, identity.workspace_id)
            except Exception:
                connection.rollback()
                raise

    def delete_target(self, identity: Identity, target_id: str, ip: str | None,
                      user_agent: str | None) -> None:
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._workspace(connection, identity.workspace_id)
                target = self._select(connection, target_id, identity.workspace_id,
                                      lock=True)
                now = _now()
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM eval_target_credential WHERE target_id = %s",
                        (target_id,),
                    )
                    cursor.execute(
                        "DELETE FROM eval_target WHERE id = %s AND workspace_id = %s",
                        (target_id, identity.workspace_id),
                    )
                self._audit(connection, identity, "target.delete", target_id,
                            {"name": target.name}, now, ip, user_agent)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def _credential(self, connection, target: Target) -> str:
        row = self._fetchone(
            connection,
            "SELECT ciphertext FROM eval_target_credential "
            "WHERE target_id = %s AND credential_type = %s LIMIT 1",
            (target.target_id, target.auth_type),
        )
        if row is None:
            raise TargetCredentialMissing()
        return decrypt_credential(self.settings, str(row["ciphertext"]))

    def _context(self, identity: Identity, target_id: str) -> TargetContext:
        with self._db().connection() as connection:
            self._workspace(connection, identity.workspace_id)
            target = self._select(connection, target_id, identity.workspace_id)
            if not target.enabled:
                raise InvalidTarget("target is disabled")
            return TargetContext(target, self._credential(connection, target))

    def _adapter(self, target: Target) -> TargetAdapter:
        return self.registry.resolve(target)

    def probe(self, identity: Identity, target_id: str, persist: bool,
              ip: str | None, user_agent: str | None) -> ProbeResult:
        context = self._context(identity, target_id)
        try:
            result = self._adapter(context.target).probe(context.target, context.token)
        except TargetError as exc:
            if persist:
                self._store_probe_error(identity, target_id, str(exc))
            raise
        if persist:
            self._store_probe(identity, context.target, result, ip, user_agent)
        return result

    def _store_probe(self, identity: Identity, target: Target, result: ProbeResult,
                     ip: str | None, user_agent: str | None) -> None:
        now = _now()
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE eval_target SET adapter_name = %s, contract_version = %s,
                        health_status = %s, last_probe_at = %s, last_probe_error = %s,
                        product_version = %s, build_version = %s, git_commit = %s,
                        capabilities_json = %s, updated_at = %s
                    WHERE id = %s AND workspace_id = %s
                    """,
                    (result.adapter_name, result.contract_version, result.health_status,
                     now, (result.error or "")[:512] or None, result.product_version,
                     result.build_version, result.git_commit,
                     json.dumps(result.capabilities, ensure_ascii=False), now,
                     target.target_id, identity.workspace_id),
                )
            self._audit(connection, identity, "target.probe", target.target_id,
                        {"health_status": result.health_status}, now, ip, user_agent)
            connection.commit()

    def _store_probe_error(self, identity: Identity, target_id: str,
                           message: str) -> None:
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE eval_target SET health_status = 'unreachable', "
                    "last_probe_at = %s, last_probe_error = %s WHERE id = %s "
                    "AND workspace_id = %s",
                    (_now(), message[:512], target_id, identity.workspace_id),
                )
            connection.commit()

    def list_chats(self, identity: Identity, target_id: str, page: int,
                   page_size: int) -> dict[str, Any]:
        context = self._context(identity, target_id)
        return self._adapter(context.target).list_chats(
            context.target, context.token, page, page_size
        )

    def get_chat(self, identity: Identity, target_id: str, chat_id: str) -> dict[str, Any]:
        context = self._context(identity, target_id)
        return self._adapter(context.target).get_chat(
            context.target, context.token, chat_id
        )

    def list_kbs(self, identity: Identity, target_id: str, page: int,
                 page_size: int) -> dict[str, Any]:
        context = self._context(identity, target_id)
        return self._adapter(context.target).list_kbs(
            context.target, context.token, page, page_size
        )

    def get_kb(self, identity: Identity, target_id: str, kb_id: str) -> dict[str, Any]:
        context = self._context(identity, target_id)
        return self._adapter(context.target).get_kb(
            context.target, context.token, kb_id
        )

    def execute(self, identity: Identity, target_id: str, request: ExecuteRequest,
                ip: str | None, user_agent: str | None) -> ExecuteResult:
        context = self._context(identity, target_id)
        try:
            result = self._adapter(context.target).execute(
                context.target, context.token, request
            )
        except TargetError as exc:
            self._audit_execute(identity, target_id, request, 0, str(exc),
                                ip, user_agent)
            raise
        self._audit_execute(identity, target_id, request, result.latency_ms, None,
                            ip, user_agent)
        return result

    def _audit_execute(self, identity: Identity, target_id: str,
                       request: ExecuteRequest, latency_ms: int,
                       error: str | None, ip: str | None,
                       user_agent: str | None) -> None:
        detail = {
            "request_id": request.request_id,
            "chat_id": request.chat_id,
            "latency_ms": latency_ms,
            "status": "failed" if error else "completed",
        }
        if error:
            detail["error"] = error[:128]
        with self._db().connection() as connection:
            self._audit(connection, identity, "target.execute", target_id, detail,
                        _now(), ip, user_agent)
            connection.commit()
