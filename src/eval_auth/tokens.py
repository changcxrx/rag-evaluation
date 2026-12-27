"""JWT access tokens and opaque refresh-token primitives."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from jwt import InvalidTokenError

from eval_platform.config import Settings

from .errors import InvalidAccessToken

JWT_ISSUER = "rag-evaluation-platform"
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_TYPE = "access"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _role_value(role: object) -> str:
    return str(getattr(role, "value", role))


def create_access_token(
    settings: Settings,
    user_id: str,
    workspace_id: str,
    role: object,
    ttl_seconds: int | None = None,
    now: datetime | None = None,
) -> str:
    issued_at = now or _now()
    ttl = settings.jwt_access_ttl if ttl_seconds is None else ttl_seconds
    payload = {
        "sub": user_id,
        "workspace_id": workspace_id,
        "role": _role_value(role),
        "iat": int(issued_at.timestamp()),
        "exp": int((issued_at + timedelta(seconds=ttl)).timestamp()),
        "jti": uuid.uuid4().hex,
        "type": ACCESS_TOKEN_TYPE,
        "iss": JWT_ISSUER,
    }
    return jwt.encode(payload, settings.jwt_secret_value, algorithm=JWT_ALGORITHM)


def decode_access_token(settings: Settings, token: str) -> dict[str, object]:
    if not token:
        raise InvalidAccessToken()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_value,
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={
                "require": [
                    "sub",
                    "workspace_id",
                    "role",
                    "iat",
                    "exp",
                    "jti",
                    "type",
                ]
            },
        )
    except InvalidTokenError as exc:
        raise InvalidAccessToken() from exc
    if payload.get("type") != ACCESS_TOKEN_TYPE:
        raise InvalidAccessToken()
    return payload


def generate_refresh_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(48)
    return raw, hash_refresh_token(raw)


def hash_refresh_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
