"""Workspace-scoped user CRUD, status control and audit application service."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

import pymysql

from eval_auth.identity import Identity
from eval_auth.permissions import Role, WorkspaceAccessDenied
from eval_auth.security import MIN_PASSWORD_LENGTH, hash_password
from eval_platform.config import Settings
from eval_storage.connections import build_mysql_database

from .errors import (
    DuplicateEmail,
    InvalidDisplayName,
    InvalidEmail,
    InvalidPassword,
    InvalidRole,
    InvalidStatusTransition,
    LastAdminProtected,
    SelfOperationForbidden,
    UserNotFound,
)

USER_COLUMNS = """
    u.id, u.workspace_id, u.email, u.display_name, u.role, u.status,
    u.last_login_at, u.created_at, u.updated_at
"""


@dataclass(frozen=True)
class ManagedUser:
    user_id: str
    workspace_id: str
    email: str
    display_name: str
    role: str
    status: int
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class UserPage:
    items: list[ManagedUser]
    page: int
    page_size: int
    total: int
    pages: int


class UserService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _db(self):
        return build_mysql_database(self.settings)

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc).replace(tzinfo=None)

    @staticmethod
    def _fetchone(
        connection, sql: str, params: tuple[Any, ...]
    ) -> dict[str, Any] | None:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            if cursor.description is None:
                return None
            columns = [description[0] for description in cursor.description]
            row = cursor.fetchone()
        return dict(zip(columns, row)) if row else None

    @staticmethod
    def _fetchall(
        connection, sql: str, params: tuple[Any, ...]
    ) -> list[dict[str, Any]]:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            columns = [description[0] for description in cursor.description]
            rows = cursor.fetchall()
        return [dict(zip(columns, row)) for row in rows]

    @staticmethod
    def _user_from_row(row: dict[str, Any]) -> ManagedUser:
        return ManagedUser(
            user_id=str(row["id"]),
            workspace_id=str(row["workspace_id"]),
            email=str(row["email"]),
            display_name=str(row["display_name"]),
            role=str(row["role"]),
            status=int(row["status"]),
            last_login_at=row["last_login_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _normalize_email(email: str) -> str:
        normalized = email.strip().lower()
        if not normalized or len(normalized) > 255:
            raise InvalidEmail()
        return normalized

    @staticmethod
    def _validate_display_name(display_name: str) -> str:
        name = display_name.strip()
        if not name or len(name) > 128:
            raise InvalidDisplayName()
        return name

    @staticmethod
    def _validate_password(password: str) -> None:
        if not isinstance(password, str) or not (
            MIN_PASSWORD_LENGTH <= len(password) <= 1024
        ):
            raise InvalidPassword()

    @staticmethod
    def _role_value(role: Role | str) -> str:
        try:
            return (role if isinstance(role, Role) else Role(role)).value
        except ValueError as exc:
            raise InvalidRole() from exc

    def _workspace(self, connection, workspace_id: str) -> dict[str, Any]:
        workspace = self._fetchone(
            connection,
            "SELECT id, status FROM workspace WHERE id = %s LIMIT 1",
            (workspace_id,),
        )
        if workspace is None or int(workspace["status"]) != 1:
            raise WorkspaceAccessDenied()
        return workspace

    def _select_user(
        self, connection, user_id: str, workspace_id: str, lock: bool = False
    ) -> dict[str, Any] | None:
        suffix = " FOR UPDATE" if lock else ""
        return self._fetchone(
            connection,
            f"""
            SELECT {USER_COLUMNS}
            FROM platform_user u
            JOIN workspace w ON w.id = u.workspace_id
            WHERE u.id = %s AND u.workspace_id = %s
            {suffix}
            """,
            (user_id, workspace_id),
        )

    def _lock_user(
        self, connection, user_id: str, workspace_id: str
    ) -> tuple[dict[str, Any], ManagedUser]:
        row = self._select_user(connection, user_id, workspace_id, lock=True)
        if row is None:
            raise UserNotFound()
        return row, self._user_from_row(row)

    def _active_admin_count(self, connection, workspace_id: str) -> int:
        rows = self._fetchall(
            connection,
            """
            SELECT u.id
            FROM platform_user u
            JOIN workspace w ON w.id = u.workspace_id
            WHERE u.workspace_id = %s AND u.role = 'admin' AND u.status = 1
              AND w.status = 1
            ORDER BY u.id
            FOR UPDATE
            """,
            (workspace_id,),
        )
        return len(rows)

    def _revoke_refresh_tokens(
        self, connection, user_id: str, now: datetime
    ) -> int:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE platform_refresh_token SET revoked_at = %s "
                "WHERE user_id = %s AND revoked_at IS NULL",
                (now, user_id),
            )
            return int(cursor.rowcount)

    def _audit(
        self,
        connection,
        identity: Identity,
        action: str,
        target_id: str,
        detail: dict[str, Any],
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO eval_audit_log
                    (workspace_id, actor_id, actor_type, action, resource_type,
                     resource_id, target_id, run_id, detail, ip, user_agent, created_at)
                VALUES (%s, %s, 'user', %s, 'platform_user', %s, NULL, NULL,
                        %s, %s, %s, %s)
                """,
                (
                    identity.workspace_id,
                    identity.user_id,
                    action,
                    target_id,
                    json.dumps(detail, ensure_ascii=False, separators=(",", ":")),
                    (ip or "")[:64] or None,
                    (user_agent or "")[:255] or None,
                    now,
                ),
            )

    def _list_filters(
        self,
        identity: Identity,
        email: str | None,
        role: Role | None,
        status: int | None,
    ) -> tuple[str, list[Any]]:
        conditions = ["u.workspace_id = %s", "w.status = 1"]
        params: list[Any] = [identity.workspace_id]
        if email:
            conditions.append("LOWER(u.email) LIKE %s")
            params.append(f"%{email.strip().lower()}%")
        if role is not None:
            conditions.append("u.role = %s")
            params.append(self._role_value(role))
        if status is not None:
            conditions.append("u.status = %s")
            params.append(status)
        return " AND ".join(conditions), params

    def list_users(
        self,
        identity: Identity,
        page: int,
        page_size: int,
        email: str | None = None,
        role: Role | None = None,
        status: int | None = None,
    ) -> UserPage:
        where, params = self._list_filters(identity, email, role, status)
        offset = (page - 1) * page_size
        with self._db().connection() as connection:
            total_row = self._fetchone(
                connection,
                f"""
                SELECT COUNT(*) AS total
                FROM platform_user u
                JOIN workspace w ON w.id = u.workspace_id
                WHERE {where}
                """,
                tuple(params),
            )
            total = int(total_row["total"] if total_row else 0)
            rows = self._fetchall(
                connection,
                f"""
                SELECT {USER_COLUMNS}
                FROM platform_user u
                JOIN workspace w ON w.id = u.workspace_id
                WHERE {where}
                ORDER BY u.created_at DESC, u.id ASC
                LIMIT %s OFFSET %s
                """,
                tuple(params + [page_size, offset]),
            )
        pages = (total + page_size - 1) // page_size
        return UserPage(
            items=[self._user_from_row(row) for row in rows],
            page=page,
            page_size=page_size,
            total=total,
            pages=pages,
        )

    def get_user(self, identity: Identity, user_id: str) -> ManagedUser:
        with self._db().connection() as connection:
            row = self._select_user(connection, user_id, identity.workspace_id)
        if row is None:
            raise UserNotFound()
        return self._user_from_row(row)

    def _prepare_new_user(
        self, email: str, display_name: str, password: str, role: Role
    ) -> tuple[str, str, str, str]:
        normalized = self._normalize_email(email)
        name = self._validate_display_name(display_name)
        self._validate_password(password)
        return normalized, name, self._role_value(role), hash_password(password)

    @staticmethod
    def _insert_new_user(
        connection,
        user_id: str,
        workspace_id: str,
        email: str,
        display_name: str,
        password_hash: str,
        role: str,
        now: datetime,
    ) -> None:
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO platform_user
                        (id, workspace_id, email, display_name, password_hash,
                         role, status, last_login_at, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, 1, NULL, %s, %s)
                    """,
                    (
                        user_id,
                        workspace_id,
                        email,
                        display_name,
                        password_hash,
                        role,
                        now,
                        now,
                    ),
                )
        except pymysql.err.IntegrityError as exc:
            raise DuplicateEmail() from exc

    def _persist_new_user(
        self,
        identity: Identity,
        user_id: str,
        email: str,
        display_name: str,
        password_hash: str,
        role: str,
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._workspace(connection, identity.workspace_id)
                self._insert_new_user(
                    connection,
                    user_id,
                    identity.workspace_id,
                    email,
                    display_name,
                    password_hash,
                    role,
                    now,
                )
                self._audit(
                    connection,
                    identity,
                    "user.create",
                    user_id,
                    {
                        "email": email,
                        "display_name": display_name,
                        "role": role,
                    },
                    now,
                    ip,
                    user_agent,
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def create_user(
        self,
        identity: Identity,
        email: str,
        display_name: str,
        password: str,
        role: Role,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> ManagedUser:
        normalized, name, role_value, password_hash = self._prepare_new_user(
            email, display_name, password, role
        )
        now = self._now()
        user_id = uuid.uuid4().hex
        self._persist_new_user(
            identity,
            user_id,
            normalized,
            name,
            password_hash,
            role_value,
            now,
            ip,
            user_agent,
        )
        return ManagedUser(
            user_id=user_id,
            workspace_id=identity.workspace_id,
            email=normalized,
            display_name=name,
            role=role_value,
            status=1,
            last_login_at=None,
            created_at=now,
            updated_at=now,
        )

    def _plan_updates(
        self,
        connection,
        identity: Identity,
        target: ManagedUser,
        display_name: str | None,
        email: str | None,
        role: Role | None,
    ) -> tuple[dict[str, Any], dict[str, dict[str, str]], tuple[str, str] | None]:
        updates: dict[str, Any] = {}
        changes: dict[str, dict[str, str]] = {}
        role_change: tuple[str, str] | None = None
        if display_name is not None:
            name = self._validate_display_name(display_name)
            if name != target.display_name:
                updates["display_name"] = name
                changes["display_name"] = {
                    "from": target.display_name,
                    "to": name,
                }
        if email is not None:
            normalized = self._normalize_email(email)
            if normalized != target.email:
                self._ensure_email_available(
                    connection, identity.workspace_id, normalized, target.user_id
                )
                updates["email"] = normalized
                changes["email"] = {"from": target.email, "to": normalized}
        if role is not None:
            role_value = self._role_value(role)
            if role_value != target.role:
                self._check_role_change(connection, identity, target, role_value)
                updates["role"] = role_value
                role_change = (target.role, role_value)
        return updates, changes, role_change

    def _audit_user_changes(
        self,
        connection,
        identity: Identity,
        target: ManagedUser,
        changes: dict[str, dict[str, str]],
        role_change: tuple[str, str] | None,
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        if changes:
            self._audit(
                connection,
                identity,
                "user.update",
                target.user_id,
                {"changes": changes},
                now,
                ip,
                user_agent,
            )
        if role_change is not None:
            self._audit(
                connection,
                identity,
                "user.role_change",
                target.user_id,
                {"from": role_change[0], "to": role_change[1]},
                now,
                ip,
                user_agent,
            )

    @staticmethod
    def _updated_user(
        target: ManagedUser, updates: dict[str, Any], now: datetime
    ) -> ManagedUser:
        return replace(
            target,
            email=str(updates.get("email", target.email)),
            display_name=str(updates.get("display_name", target.display_name)),
            role=str(updates.get("role", target.role)),
            updated_at=now,
        )

    def update_user(
        self,
        identity: Identity,
        user_id: str,
        display_name: str | None = None,
        email: str | None = None,
        role: Role | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> ManagedUser:
        now = self._now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                _, target = self._lock_user(
                    connection, user_id, identity.workspace_id
                )
                updates, changes, role_change = self._plan_updates(
                    connection, identity, target, display_name, email, role
                )
                if not updates:
                    connection.commit()
                    return target
                updates["updated_at"] = now
                self._update_user_columns(
                    connection, identity.workspace_id, target.user_id, updates
                )
                self._audit_user_changes(
                    connection,
                    identity,
                    target,
                    changes,
                    role_change,
                    now,
                    ip,
                    user_agent,
                )
                connection.commit()
            except pymysql.err.IntegrityError as exc:
                connection.rollback()
                raise DuplicateEmail() from exc
            except Exception:
                connection.rollback()
                raise
        return self._updated_user(target, updates, now)

    def _ensure_email_available(
        self,
        connection,
        workspace_id: str,
        email: str,
        exclude_user_id: str,
    ) -> None:
        row = self._fetchone(
            connection,
            "SELECT id FROM platform_user WHERE workspace_id = %s "
            "AND email = %s AND id <> %s LIMIT 1",
            (workspace_id, email, exclude_user_id),
        )
        if row is not None:
            raise DuplicateEmail()

    def _check_role_change(
        self,
        connection,
        identity: Identity,
        target: ManagedUser,
        new_role: str,
    ) -> None:
        if target.user_id == identity.user_id:
            raise SelfOperationForbidden()
        if target.role == "admin" and new_role != "admin":
            if self._active_admin_count(connection, identity.workspace_id) <= 1:
                raise LastAdminProtected()

    @staticmethod
    def _update_user_columns(
        connection,
        workspace_id: str,
        user_id: str,
        updates: dict[str, Any],
    ) -> None:
        columns = ", ".join(f"{column} = %s" for column in updates)
        values = list(updates.values()) + [user_id, workspace_id]
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE platform_user SET {columns} "
                "WHERE id = %s AND workspace_id = %s",
                tuple(values),
            )

    def disable_user(
        self,
        identity: Identity,
        user_id: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> ManagedUser:
        now = self._now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                _, target = self._lock_user(
                    connection, user_id, identity.workspace_id
                )
                if target.status != 1:
                    raise InvalidStatusTransition()
                if target.user_id == identity.user_id:
                    raise SelfOperationForbidden()
                if target.role == "admin":
                    if self._active_admin_count(
                        connection, identity.workspace_id
                    ) <= 1:
                        raise LastAdminProtected()
                self._update_user_columns(
                    connection,
                    identity.workspace_id,
                    target.user_id,
                    {"status": 0, "updated_at": now},
                )
                revoked = self._revoke_refresh_tokens(
                    connection, target.user_id, now
                )
                self._audit(
                    connection,
                    identity,
                    "user.disable",
                    target.user_id,
                    {"revoked_refresh_tokens": revoked},
                    now,
                    ip,
                    user_agent,
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return replace(target, status=0, updated_at=now)

    def enable_user(
        self,
        identity: Identity,
        user_id: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> ManagedUser:
        now = self._now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                _, target = self._lock_user(
                    connection, user_id, identity.workspace_id
                )
                if target.status != 0:
                    raise InvalidStatusTransition()
                self._update_user_columns(
                    connection,
                    identity.workspace_id,
                    target.user_id,
                    {"status": 1, "updated_at": now},
                )
                self._audit(
                    connection,
                    identity,
                    "user.enable",
                    target.user_id,
                    {},
                    now,
                    ip,
                    user_agent,
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return replace(target, status=1, updated_at=now)

    def reset_password(
        self,
        identity: Identity,
        user_id: str,
        new_password: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        self._validate_password(new_password)
        now = self._now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                _, target = self._lock_user(
                    connection, user_id, identity.workspace_id
                )
                self._update_user_columns(
                    connection,
                    identity.workspace_id,
                    target.user_id,
                    {
                        "password_hash": hash_password(new_password),
                        "updated_at": now,
                    },
                )
                revoked = self._revoke_refresh_tokens(
                    connection, target.user_id, now
                )
                self._audit(
                    connection,
                    identity,
                    "user.password_reset",
                    target.user_id,
                    {"revoked_refresh_tokens": revoked},
                    now,
                    ip,
                    user_agent,
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
