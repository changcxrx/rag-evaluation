from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi import Depends, HTTPException
from fastapi.testclient import TestClient

from eval_auth.dependencies import get_current_identity, require_permission
from eval_auth.errors import AdminAlreadyExists
from eval_auth.permissions import (
    Permission,
    Role,
    WorkspaceAccessDenied,
    ensure_workspace_access,
    has_permission,
)
from eval_auth.router import COOKIE_PATH, CSRF_COOKIE, CSRF_COOKIE_PATH, REFRESH_COOKIE
from eval_auth.security import hash_password, verify_password
from eval_auth.service import AuthService
from eval_auth.tokens import create_access_token
from eval_api.main import create_app
from eval_platform.config import get_settings
from support import query, require_test_database

pytestmark = pytest.mark.integration

DEFAULT_WORKSPACE = "8945dcbdf7a957b9a91b78344286ea93"
PASSWORD = "Correct-Horse-Battery-42!"


@pytest.fixture(autouse=True)
def auth_database():
    require_test_database()
    query("DELETE FROM platform_refresh_token")
    query("DELETE FROM platform_user")
    query("DELETE FROM workspace")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    query(
        "INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
        "VALUES (%s, %s, %s, 1, %s, %s)",
        (DEFAULT_WORKSPACE, "Default Workspace", "default", now, now),
    )
    yield
    query("DELETE FROM platform_refresh_token")
    query("DELETE FROM platform_user")
    query("DELETE FROM workspace")


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def make_user(
    email: str,
    role: Role = Role.VIEWER,
    status: int = 1,
    workspace_id: str = DEFAULT_WORKSPACE,
) -> str:
    user_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    query(
        """
        INSERT INTO platform_user
            (id, workspace_id, email, display_name, password_hash, role,
             status, last_login_at, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, %s, %s)
        """,
        (
            user_id,
            workspace_id,
            email,
            role.value.title(),
            hash_password(PASSWORD),
            role.value,
            status,
            now,
            now,
        ),
    )
    return user_id


def make_workspace(slug: str) -> str:
    workspace_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    query(
        "INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
        "VALUES (%s, %s, %s, 1, %s, %s)",
        (workspace_id, slug.title(), slug, now, now),
    )
    return workspace_id


def login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )


def access_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_login_returns_access_token_and_http_only_refresh_cookie(client):
    make_user("viewer@example.test")

    response = login(client, "VIEWER@example.test")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert payload["expires_in"] == 900
    assert payload["user"]["email"] == "viewer@example.test"
    assert payload["user"]["role"] == "viewer"
    assert "password" not in response.text.lower()
    assert "refresh_token" not in payload
    assert payload["access_token"]
    assert client.cookies.get(REFRESH_COOKIE)
    assert client.cookies.get(CSRF_COOKIE)
    set_cookie_lines = response.headers.get_list("set-cookie")
    refresh_cookie = next(
        line for line in set_cookie_lines if line.startswith(f"{REFRESH_COOKIE}=")
    )
    csrf_cookie = next(
        line for line in set_cookie_lines if line.startswith(f"{CSRF_COOKIE}=")
    )
    assert "HttpOnly" in refresh_cookie
    assert "HttpOnly" not in csrf_cookie
    assert "samesite=strict" in refresh_cookie.lower()
    assert f"Path={COOKIE_PATH}" in refresh_cookie
    assert f"Path={CSRF_COOKIE_PATH}" in csrf_cookie

    me = client.get(
        "/api/v1/auth/me",
        headers=access_headers(payload["access_token"]),
    )
    assert me.status_code == 200
    assert me.json()["workspace_id"] == DEFAULT_WORKSPACE


def test_login_rejects_wrong_password_unknown_and_disabled_user_consistently(client):
    make_user("viewer@example.test")
    make_user("disabled@example.test", status=0)

    responses = [
        login(client, "viewer@example.test", "Wrong-Password-000!"),
        login(client, "unknown@example.test", "Wrong-Password-000!"),
        login(client, "disabled@example.test", PASSWORD),
    ]

    for response in responses:
        assert response.status_code == 401
        assert response.json()["detail"] == "invalid_credentials"
        assert "disabled@example.test" not in response.text
        assert "password" not in response.text.lower()


def test_access_token_expiry_and_invalid_token_are_rejected(client):
    user_id = make_user("viewer@example.test")
    settings = get_settings()
    expired = create_access_token(
        settings,
        user_id,
        DEFAULT_WORKSPACE,
        Role.VIEWER,
        ttl_seconds=-1,
    )

    for token in (expired, "not-a-jwt"):
        response = client.get(
            "/api/v1/auth/me",
            headers=access_headers(token),
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "invalid_access_token"

    missing = client.get("/api/v1/auth/me")
    assert missing.status_code == 401
    assert missing.json()["detail"] == "unauthenticated"


def test_refresh_rotates_and_rejects_reuse_of_old_token(client):
    user_id = make_user("viewer@example.test")
    login_response = login(client, "viewer@example.test")
    old_refresh = client.cookies.get(REFRESH_COOKIE)
    old_csrf = client.cookies.get(CSRF_COOKIE)
    assert login_response.status_code == 200

    refreshed = client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": old_csrf},
    )
    assert refreshed.status_code == 200, refreshed.text
    new_refresh = client.cookies.get(REFRESH_COOKIE)
    assert new_refresh and new_refresh != old_refresh

    with TestClient(create_app()) as old_client:
        old_client.cookies.set(REFRESH_COOKIE, old_refresh, path=COOKIE_PATH)
        old_client.cookies.set(CSRF_COOKIE, old_csrf, path=CSRF_COOKIE_PATH)
        reused = old_client.post(
            "/api/v1/auth/refresh",
            headers={"X-CSRF-Token": old_csrf},
        )
    assert reused.status_code == 401
    assert reused.json()["detail"] == "invalid_refresh_token"

    rows = query(
        "SELECT token_hash, revoked_at FROM platform_refresh_token "
        "WHERE user_id = %s ORDER BY created_at",
        (user_id,),
    )
    assert len(rows) == 2
    assert rows[0][1] is not None
    assert rows[1][1] is None
    assert all(len(row[0]) == 64 for row in rows)
    assert old_refresh not in {row[0] for row in rows}


def test_logout_revokes_refresh_token_and_clears_cookies(client):
    user_id = make_user("viewer@example.test")
    assert login(client, "viewer@example.test").status_code == 200
    old_refresh = client.cookies.get(REFRESH_COOKIE)
    csrf = client.cookies.get(CSRF_COOKIE)

    response = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 204
    assert not client.cookies.get(REFRESH_COOKIE)

    with TestClient(create_app()) as old_client:
        old_client.cookies.set(REFRESH_COOKIE, old_refresh, path=COOKIE_PATH)
        old_client.cookies.set(CSRF_COOKIE, csrf, path=CSRF_COOKIE_PATH)
        reused = old_client.post(
            "/api/v1/auth/refresh",
            headers={"X-CSRF-Token": csrf},
        )
    assert reused.status_code == 401

    rows = query(
        "SELECT revoked_at FROM platform_refresh_token WHERE user_id = %s",
        (user_id,),
    )
    assert len(rows) == 1
    assert rows[0][0] is not None


def test_refresh_and_logout_require_csrf(client):
    make_user("viewer@example.test")
    assert login(client, "viewer@example.test").status_code == 200

    refresh = client.post("/api/v1/auth/refresh")
    logout = client.post("/api/v1/auth/logout")

    assert refresh.status_code == 403
    assert refresh.json()["detail"] == "csrf_failed"
    assert logout.status_code == 403
    assert logout.json()["detail"] == "csrf_failed"


def test_role_permission_matrix_and_http_enforcement():
    make_user("admin@example.test", Role.ADMIN)
    make_user("editor@example.test", Role.EDITOR)
    make_user("viewer@example.test", Role.VIEWER)
    app = create_app()

    @app.get("/test/permission")
    def permission_probe(
        _identity=Depends(require_permission(Permission.CREATE)),
    ):
        return {"ok": True}

    with TestClient(app) as probe_client:
        for email, expected in (
            ("admin@example.test", 200),
            ("editor@example.test", 200),
            ("viewer@example.test", 403),
        ):
            assert login(probe_client, email).status_code == 200
            token = login(probe_client, email).json()["access_token"]
            response = probe_client.get(
                "/test/permission",
                headers=access_headers(token),
            )
            assert response.status_code == expected, (email, response.text)
            probe_client.cookies.clear()

        assert probe_client.get("/test/permission").status_code == 401

    assert Permission.VIEW in {
        permission
        for permission in Permission
        if has_permission(Role.VIEWER, permission)
    }


def test_role_change_affects_existing_access_token(client):
    user_id = make_user("viewer@example.test")
    assert login(client, "viewer@example.test").status_code == 200
    token = login(client, "viewer@example.test").json()["access_token"]
    assert client.get("/api/v1/auth/me", headers=access_headers(token)).json()["role"] == "viewer"

    query("UPDATE platform_user SET role = 'editor' WHERE id = %s", (user_id,))
    changed = client.get("/api/v1/auth/me", headers=access_headers(token))
    assert changed.status_code == 200
    assert changed.json()["role"] == "editor"


def test_disabled_user_loses_access_after_login(client):
    user_id = make_user("viewer@example.test")
    assert login(client, "viewer@example.test").status_code == 200
    token = login(client, "viewer@example.test").json()["access_token"]
    query("UPDATE platform_user SET status = 0 WHERE id = %s", (user_id,))

    response = client.get("/api/v1/auth/me", headers=access_headers(token))
    assert response.status_code == 401
    assert response.json()["detail"] == "account_disabled"


def test_workspace_isolation_and_cross_workspace_token_rejected():
    make_user("default@example.test", Role.VIEWER)
    other_workspace = make_workspace("other")
    other_user = make_user(
        "other@example.test",
        Role.VIEWER,
        workspace_id=other_workspace,
    )
    settings = get_settings()
    app = create_app()

    @app.get("/test/workspace/{workspace_id}")
    def workspace_probe(
        workspace_id: str,
        identity=Depends(get_current_identity),
    ):
        try:
            ensure_workspace_access(identity, workspace_id)
        except WorkspaceAccessDenied as exc:
            raise HTTPException(status_code=404, detail=exc.code) from exc
        return {"workspace_id": identity.workspace_id}

    own_token = create_access_token(
        settings,
        other_user,
        other_workspace,
        Role.VIEWER,
    )
    wrong_token = create_access_token(
        settings,
        other_user,
        DEFAULT_WORKSPACE,
        Role.VIEWER,
    )

    with TestClient(app) as client:
        own = client.get(
            f"/test/workspace/{other_workspace}",
            headers=access_headers(own_token),
        )
        assert own.status_code == 200
        cross = client.get(
            f"/test/workspace/{DEFAULT_WORKSPACE}",
            headers=access_headers(own_token),
        )
        assert cross.status_code == 404
        mismatch = client.get(
            "/api/v1/auth/me",
            headers=access_headers(wrong_token),
        )
        assert mismatch.status_code == 401

    identity = AuthService(settings).authenticate_access(own_token)
    with pytest.raises(WorkspaceAccessDenied):
        ensure_workspace_access(identity, DEFAULT_WORKSPACE)


def test_create_admin_is_argon2id_and_rejects_duplicate():
    service = AuthService(get_settings())
    user = service.create_admin(
        "admin@example.test",
        "Admin",
        "A-Strong-Admin-Pass-42!",
    )
    row = query(
        "SELECT password_hash, role FROM platform_user WHERE id = %s",
        (user.id,),
    )
    assert row[0][1] == "admin"
    assert row[0][0].startswith("$argon2id$")
    assert verify_password(row[0][0], "A-Strong-Admin-Pass-42!")
    with pytest.raises(AdminAlreadyExists):
        service.create_admin(
            "second-admin@example.test",
            "Second Admin",
            "A-Strong-Admin-Pass-43!",
        )
