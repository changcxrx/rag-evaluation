from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from eval_auth.errors import InvalidAccessToken
from eval_auth.permissions import Permission, Role, has_permission
from eval_auth.security import hash_password, needs_rehash, verify_password
from eval_auth.tokens import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from eval_platform.config import get_settings


def test_passwords_use_argon2id_and_verify():
    digest = hash_password("A-Strong-Password-42!")

    assert digest.startswith("$argon2id$")
    assert digest != "A-Strong-Password-42!"
    assert verify_password(digest, "A-Strong-Password-42!")
    assert not verify_password(digest, "wrong-password")
    assert not needs_rehash(digest)


def test_access_token_contains_required_claims():
    settings = get_settings()
    token = create_access_token(
        settings,
        "user-id",
        "workspace-id",
        Role.EDITOR,
    )

    payload = decode_access_token(settings, token)

    assert payload["sub"] == "user-id"
    assert payload["workspace_id"] == "workspace-id"
    assert payload["role"] == "editor"
    assert payload["iss"] == "rag-evaluation-platform"
    assert payload["type"] == "access"
    assert payload["jti"]
    assert payload["iat"] < payload["exp"]


def test_expired_access_token_is_rejected():
    settings = get_settings()
    now = datetime.now(timezone.utc)
    token = create_access_token(
        settings,
        "user-id",
        "workspace-id",
        Role.VIEWER,
        ttl_seconds=-1,
        now=now - timedelta(seconds=1),
    )

    with pytest.raises(InvalidAccessToken):
        decode_access_token(settings, token)


def test_refresh_token_is_random_and_hash_is_sha256():
    raw, digest = generate_refresh_token()
    raw2, digest2 = generate_refresh_token()

    assert raw != raw2
    assert raw != digest
    assert len(digest) == 64
    assert digest == hash_refresh_token(raw)
    assert digest2 == hash_refresh_token(raw2)


def test_role_permission_matrix():
    assert has_permission(Role.ADMIN, Permission.MANAGE_USERS)
    assert has_permission(Role.ADMIN, Permission.MANAGE_SYSTEM)
    assert has_permission(Role.EDITOR, Permission.CREATE)
    assert has_permission(Role.EDITOR, Permission.UPDATE)
    assert has_permission(Role.EDITOR, Permission.DELETE)
    assert not has_permission(Role.EDITOR, Permission.MANAGE_USERS)
    assert has_permission(Role.VIEWER, Permission.VIEW)
    assert not has_permission(Role.VIEWER, Permission.CREATE)
    assert not has_permission(Role.VIEWER, Permission.MANAGE_SYSTEM)
