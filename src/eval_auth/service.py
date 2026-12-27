"""Authentication application service backed by MySQL."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import pymysql

from eval_platform.config import Settings
from eval_storage.connections import build_mysql_database

from .errors import (
    AccountDisabled,
    AdminAlreadyExists,
    DuplicateUser,
    InvalidAccessToken,
    InvalidCredentials,
    InvalidRefreshToken,
)
from .identity import Identity
from .permissions import Role
from .security import (
    MIN_PASSWORD_LENGTH,
    dummy_password_hash,
    hash_password,
    verify_password,
)
from .tokens import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)


@dataclass(frozen=True)
class UserRecord:
    id: str
    workspace_id: str
    email: str
    display_name: str
    password_hash: str
    role: str
    status: int
    workspace_status: int
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Session:
    access_token: str
    refresh_token: str
    expires_in: int
    user: UserRecord


class AuthService:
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
    def _user_from_row(row: dict[str, Any]) -> UserRecord:
        return UserRecord(
            id=str(row["id"]),
            workspace_id=str(row["workspace_id"]),
            email=str(row["email"]),
            display_name=str(row["display_name"]),
            password_hash=str(row["password_hash"]),
            role=str(row["role"]),
            status=int(row["status"]),
            workspace_status=int(row["workspace_status"]),
            last_login_at=row["last_login_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _normalize_email(email: str) -> str:
        return email.strip().lower()

    def _find_by_email(self, connection, email: str) -> UserRecord | None:
        row = self._fetchone(
            connection,
            """
            SELECT u.id, u.workspace_id, u.email, u.display_name, u.password_hash,
                   u.role, u.status, u.last_login_at, u.created_at, u.updated_at,
                   w.status AS workspace_status
            FROM platform_user u
            JOIN workspace w ON w.id = u.workspace_id
            WHERE u.email = %s AND w.slug = 'default'
            LIMIT 1
            """,
            (email,),
        )
        return self._user_from_row(row) if row else None

    def _find_by_id(self, connection, user_id: str) -> UserRecord | None:
        row = self._fetchone(
            connection,
            """
            SELECT u.id, u.workspace_id, u.email, u.display_name, u.password_hash,
                   u.role, u.status, u.last_login_at, u.created_at, u.updated_at,
                   w.status AS workspace_status
            FROM platform_user u
            JOIN workspace w ON w.id = u.workspace_id
            WHERE u.id = %s
            LIMIT 1
            """,
            (user_id,),
        )
        return self._user_from_row(row) if row else None

    def _default_workspace(
        self, connection, slug: str = "default"
    ) -> dict[str, Any] | None:
        return self._fetchone(
            connection,
            "SELECT id, slug, status FROM workspace WHERE slug = %s LIMIT 1",
            (slug,),
        )

    def workbench_workspace(self) -> str | None:
        with self._db().connection() as connection:
            workspace = self._default_workspace(connection)
        return str(workspace["id"]) if workspace and workspace["status"] == 1 else None

    def _insert_refresh(
        self,
        connection,
        user_id: str,
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> str:
        raw, digest = generate_refresh_token()
        expires_at = now + timedelta(seconds=self.settings.jwt_refresh_ttl)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO platform_refresh_token
                    (id, user_id, token_hash, expires_at, revoked_at, ip, user_agent, created_at)
                VALUES (%s, %s, %s, %s, NULL, %s, %s, %s)
                """,
                (
                    uuid.uuid4().hex,
                    user_id,
                    digest,
                    expires_at,
                    (ip or "")[:64] or None,
                    (user_agent or "")[:255] or None,
                    now,
                ),
            )
        return raw

    def _issue_access(self, user: UserRecord, role: Role) -> str:
        return create_access_token(
            self.settings,
            user.id,
            user.workspace_id,
            role,
        )

    def _load_refresh_session(
        self, connection, digest: str, now: datetime
    ) -> tuple[dict[str, Any], UserRecord, Role]:
        row = self._fetchone(
            connection,
            """
            SELECT rt.id AS refresh_id, rt.revoked_at, rt.expires_at,
                   u.id, u.workspace_id, u.email, u.display_name,
                   u.password_hash, u.role, u.status, u.last_login_at,
                   u.created_at, u.updated_at, w.status AS workspace_status
            FROM platform_refresh_token rt
            JOIN platform_user u ON u.id = rt.user_id
            JOIN workspace w ON w.id = u.workspace_id
            WHERE rt.token_hash = %s
            FOR UPDATE
            """,
            (digest,),
        )
        if row is None or row["revoked_at"] is not None:
            raise InvalidRefreshToken()
        if row["expires_at"] <= now:
            raise InvalidRefreshToken()
        user = self._user_from_row(row)
        if user.status != 1 or user.workspace_status != 1:
            raise AccountDisabled()
        try:
            role = Role(user.role)
        except ValueError as exc:
            raise InvalidRefreshToken() from exc
        return row, user, role

    def _rotate_refresh(
        self,
        connection,
        row: dict[str, Any],
        user_id: str,
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> str:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE platform_refresh_token SET revoked_at = %s "
                "WHERE id = %s AND revoked_at IS NULL",
                (now, row["refresh_id"]),
            )
            if cursor.rowcount != 1:
                raise InvalidRefreshToken()
        return self._insert_refresh(connection, user_id, now, ip, user_agent)

    def login(
        self,
        email: str,
        password: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> Session:
        normalized = self._normalize_email(email)
        with self._db().connection() as connection:
            user = self._find_by_email(connection, normalized)
            if user is None:
                verify_password(dummy_password_hash(), password)
                raise InvalidCredentials()
            if not verify_password(user.password_hash, password):
                raise InvalidCredentials()
            if user.status != 1 or user.workspace_status != 1:
                raise InvalidCredentials()
            try:
                role = Role(user.role)
            except ValueError as exc:
                raise InvalidCredentials() from exc

            now = self._now()
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE platform_user SET last_login_at = %s, updated_at = %s "
                    "WHERE id = %s",
                    (now, now, user.id),
                )
            connection.commit()
            access_token = self._issue_access(user, role)
            refresh_token = self._insert_refresh(
                connection, user.id, now, ip, user_agent
            )
            connection.commit()
        return Session(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=self.settings.jwt_access_ttl,
            user=user,
        )

    def refresh(
        self,
        raw_refresh_token: str | None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> Session:
        if not raw_refresh_token:
            raise InvalidRefreshToken()
        digest = hash_refresh_token(raw_refresh_token)
        now = self._now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                row, user, role = self._load_refresh_session(connection, digest, now)
                new_refresh = self._rotate_refresh(
                    connection, row, user.id, now, ip, user_agent
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

        return Session(
            access_token=self._issue_access(user, role),
            refresh_token=new_refresh,
            expires_in=self.settings.jwt_access_ttl,
            user=user,
        )

    def logout(self, raw_refresh_token: str | None) -> None:
        if not raw_refresh_token:
            return
        digest = hash_refresh_token(raw_refresh_token)
        with self._db().connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE platform_refresh_token SET revoked_at = %s "
                    "WHERE token_hash = %s AND revoked_at IS NULL",
                    (self._now(), digest),
                )
            connection.commit()

    def authenticate_access(self, token: str) -> Identity:
        payload = decode_access_token(self.settings, token)
        user_id = str(payload["sub"])
        with self._db().connection() as connection:
            user = self._find_by_id(connection, user_id)
        if user is None:
            raise InvalidAccessToken()
        if str(payload["workspace_id"]) != user.workspace_id:
            raise InvalidAccessToken()
        if user.status != 1 or user.workspace_status != 1:
            raise AccountDisabled()
        try:
            role = Role(user.role)
        except ValueError as exc:
            raise InvalidAccessToken() from exc
        return Identity(
            user_id=user.id,
            workspace_id=user.workspace_id,
            role=role,
            auth_type="access_token",
        )

    def get_user(self, identity: Identity) -> UserRecord:
        with self._db().connection() as connection:
            user = self._find_by_id(connection, identity.user_id)
        if user is None or user.workspace_id != identity.workspace_id:
            raise InvalidAccessToken()
        if user.status != 1 or user.workspace_status != 1:
            raise AccountDisabled()
        return user

    def _insert_user(
        self,
        connection,
        workspace_id: str,
        email: str,
        display_name: str,
        password: str,
        role: Role,
    ) -> UserRecord:
        now = self._now()
        user_id = uuid.uuid4().hex
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO platform_user
                    (id, workspace_id, email, display_name, password_hash, role,
                     status, last_login_at, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, 1, NULL, %s, %s)
                """,
                (
                    user_id,
                    workspace_id,
                    email,
                    display_name,
                    hash_password(password),
                    role.value,
                    now,
                    now,
                ),
            )
        connection.commit()
        return UserRecord(
            id=user_id,
            workspace_id=workspace_id,
            email=email,
            display_name=display_name,
            password_hash="",
            role=role.value,
            status=1,
            workspace_status=1,
            last_login_at=None,
            created_at=now,
            updated_at=now,
        )

    def _validate_new_user(
        self, email: str, display_name: str, password: str
    ) -> tuple[str, str]:
        normalized = self._normalize_email(email)
        if not normalized or len(normalized) > 255:
            raise ValueError("account must contain 1–255 characters")
        name = display_name.strip()
        if not name:
            raise ValueError("display_name must not be blank")
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(
                f"password must be at least {MIN_PASSWORD_LENGTH} characters"
            )
        return normalized, name

    def create_user(
        self,
        email: str,
        display_name: str,
        password: str,
        role: Role = Role.VIEWER,
        workspace_slug: str = "default",
    ) -> UserRecord:
        normalized, name = self._validate_new_user(email, display_name, password)
        if not isinstance(role, Role):
            role = Role(role)
        with self._db().connection() as connection:
            workspace = self._default_workspace(connection, workspace_slug)
            if workspace is None or int(workspace["status"]) != 1:
                raise RuntimeError("workspace is not available")
            try:
                return self._insert_user(
                    connection,
                    str(workspace["id"]),
                    normalized,
                    name,
                    password,
                    role,
                )
            except pymysql.err.IntegrityError as exc:
                raise DuplicateUser() from exc

    def create_admin(self, email: str, display_name: str, password: str) -> UserRecord:
        normalized, name = self._validate_new_user(email, display_name, password)
        with self._db().connection() as connection:
            workspace = self._default_workspace(connection)
            if workspace is None or int(workspace["status"]) != 1:
                raise RuntimeError("default workspace is not available")
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM platform_user u
                    JOIN workspace w ON w.id = u.workspace_id
                    WHERE w.slug = 'default' AND u.role = 'admin'
                    """
                )
                if int(cursor.fetchone()[0]) > 0:
                    raise AdminAlreadyExists()
            try:
                return self._insert_user(
                    connection,
                    str(workspace["id"]),
                    normalized,
                    name,
                    password,
                    Role.ADMIN,
                )
            except pymysql.err.IntegrityError as exc:
                raise DuplicateUser() from exc
