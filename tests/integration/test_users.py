from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from eval_auth.identity import Identity
from eval_auth.permissions import Role
from eval_auth.security import hash_password, verify_password
from eval_auth.tokens import create_access_token
from eval_users.errors import LastAdminProtected
from eval_users.service import UserService
from eval_api.main import create_app
from eval_platform.config import get_settings
from support import query, require_test_database

pytestmark = pytest.mark.integration

DEFAULT_WORKSPACE = "8945dcbdf7a957b9a91b78344286ea93"
PASSWORD = "Correct-Horse-Battery-42!"
NEW_PASSWORD = "New-Correct-Horse-Battery-42!"
PASSWORD_HASH = hash_password(PASSWORD)


@pytest.fixture(autouse=True)
def user_database():
    require_test_database()
    for table in ("eval_audit_log", "platform_refresh_token", "platform_user", "workspace"):
        query(f"DELETE FROM {table}")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    query(
        "INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
        "VALUES (%s, %s, 'default', 1, %s, %s)",
        (DEFAULT_WORKSPACE, "Default Workspace", now, now),
    )
    yield
    for table in ("eval_audit_log", "platform_refresh_token", "platform_user", "workspace"):
        query(f"DELETE FROM {table}")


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
            email.split("@")[0],
            PASSWORD_HASH,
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


def headers(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    response = login(client, email, password)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_admin_lists_users_with_pagination_search_and_filters(client):
    make_user("admin@example.test", Role.ADMIN)
    make_user("alpha@example.test", Role.VIEWER)
    make_user("beta@example.test", Role.EDITOR)
    make_user("disabled@example.test", Role.VIEWER, status=0)
    auth = headers(client, "admin@example.test")

    first_page = client.get(
        "/api/v1/users",
        params={"page": 1, "page_size": 2},
        headers=auth,
    )
    assert first_page.status_code == 200, first_page.text
    page = first_page.json()
    assert page["total"] == 4
    assert page["pages"] == 2
    assert len(page["items"]) == 2
    assert set(page["items"][0]) == {
        "user_id",
        "email",
        "display_name",
        "role",
        "status",
        "created_at",
        "updated_at",
    }
    assert all(item["created_at"].endswith("Z") for item in page["items"])
    assert "password" not in first_page.text.lower()

    searched = client.get(
        "/api/v1/users", params={"email": "ALPHA"}, headers=auth
    )
    assert searched.status_code == 200
    assert [item["email"] for item in searched.json()["items"]] == [
        "alpha@example.test"
    ]

    editors = client.get(
        "/api/v1/users", params={"role": "editor"}, headers=auth
    )
    assert editors.status_code == 200
    assert [item["email"] for item in editors.json()["items"]] == [
        "beta@example.test"
    ]

    disabled = client.get(
        "/api/v1/users", params={"status": 0}, headers=auth
    )
    assert disabled.status_code == 200
    assert [item["email"] for item in disabled.json()["items"]] == [
        "disabled@example.test"
    ]


def test_admin_creates_user_with_argon2id_and_audit(client):
    make_user("admin@example.test", Role.ADMIN)
    auth = headers(client, "admin@example.test")

    response = client.post(
        "/api/v1/users",
        headers=auth,
        json={
            "email": "new@example.test",
            "display_name": "New User",
            "password": "A-Strong-Password-42!",
            "role": "editor",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["email"] == "new@example.test"
    assert body["display_name"] == "New User"
    assert body["role"] == "editor"
    assert body["status"] == 1
    assert "password" not in response.text.lower()

    row = query(
        "SELECT password_hash, role, workspace_id FROM platform_user "
        "WHERE email = %s",
        ("new@example.test",),
    )
    assert row[0][0].startswith("$argon2id$")
    assert verify_password(row[0][0], "A-Strong-Password-42!")
    assert row[0][1] == "editor"
    assert row[0][2] == DEFAULT_WORKSPACE

    audit = query(
        "SELECT workspace_id, actor_id, action, resource_id FROM eval_audit_log "
        "WHERE action = 'user.create'"
    )
    assert len(audit) == 1
    assert audit[0][0] == DEFAULT_WORKSPACE
    assert audit[0][1] == query(
        "SELECT id FROM platform_user WHERE email = 'admin@example.test'"
    )[0][0]
    assert audit[0][2] == "user.create"

    duplicate = client.post(
        "/api/v1/users",
        headers=auth,
        json={
            "email": "NEW@example.test",
            "display_name": "Duplicate",
            "password": "A-Strong-Password-42!",
            "role": "viewer",
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "user_exists"

    forbidden_field = client.post(
        "/api/v1/users",
        headers=auth,
        json={
            "email": "other@example.test",
            "display_name": "Other",
            "password": "A-Strong-Password-42!",
            "workspace_id": "attacker-workspace",
        },
    )
    assert forbidden_field.status_code == 422

    invalid_role = client.post(
        "/api/v1/users",
        headers=auth,
        json={
            "email": "role@example.test",
            "display_name": "Role",
            "password": "A-Strong-Password-42!",
            "role": "owner",
        },
    )
    assert invalid_role.status_code == 422

    short_password = client.post(
        "/api/v1/users",
        headers=auth,
        json={
            "email": "short@example.test",
            "display_name": "Short",
            "password": "Short7!",
        },
    )
    assert short_password.status_code == 422
    assert short_password.json()["detail"] == "invalid_password"
    assert "Short7!" not in short_password.text


def test_user_password_minimum_is_eight_characters(client):
    make_user("admin@example.test", Role.ADMIN)
    auth = headers(client, "admin@example.test")

    accepted = client.post(
        "/api/v1/users",
        headers=auth,
        json={
            "email": "eight@example.test",
            "display_name": "Eight",
            "password": "12345678",
        },
    )
    assert accepted.status_code == 201, accepted.text
    row = query(
        "SELECT password_hash FROM platform_user WHERE email = %s",
        ("eight@example.test",),
    )
    assert verify_password(row[0][0], "12345678")

    reset = client.post(
        f"/api/v1/users/{accepted.json()['user_id']}/reset-password",
        headers=auth,
        json={"new_password": "87654321"},
    )
    assert reset.status_code == 204, reset.text
    row = query(
        "SELECT password_hash FROM platform_user WHERE email = %s",
        ("eight@example.test",),
    )
    assert verify_password(row[0][0], "87654321")


def test_user_detail_and_workspace_isolation(client):
    make_user("admin@example.test", Role.ADMIN)
    target = make_user("target@example.test")
    other_workspace = make_workspace("other")
    other_admin = make_user(
        "other-admin@example.test", Role.ADMIN, workspace_id=other_workspace
    )
    other_user = make_user(
        "other-user@example.test", Role.VIEWER, workspace_id=other_workspace
    )
    auth = headers(client, "admin@example.test")

    detail = client.get(f"/api/v1/users/{target}", headers=auth)
    assert detail.status_code == 200
    assert detail.json()["user_id"] == target

    missing = client.get(f"/api/v1/users/{'0' * 32}", headers=auth)
    assert missing.status_code == 404

    cross = client.get(f"/api/v1/users/{other_user}", headers=auth)
    assert cross.status_code == 404
    cross_patch = client.patch(
        f"/api/v1/users/{other_user}",
        headers=auth,
        json={"display_name": "Cross"},
    )
    assert cross_patch.status_code == 404
    cross_disable = client.post(
        f"/api/v1/users/{other_user}/disable", headers=auth
    )
    assert cross_disable.status_code == 404

    listing = client.get("/api/v1/users", headers=auth)
    assert listing.status_code == 200
    assert other_user not in {item["user_id"] for item in listing.json()["items"]}
    assert "other-user@example.test" not in {
        item["email"] for item in listing.json()["items"]
    }

    with TestClient(create_app()) as other_client:
        other_token = create_access_token(
            get_settings(),
            other_admin,
            other_workspace,
            Role.ADMIN,
        )
        other_auth = {"Authorization": f"Bearer {other_token}"}
        own_list = other_client.get("/api/v1/users", headers=other_auth)
        assert own_list.status_code == 200
        assert target not in {item["user_id"] for item in own_list.json()["items"]}
        assert other_admin in {item["user_id"] for item in own_list.json()["items"]}


def test_update_profile_email_role_and_reject_immutable_fields(client):
    make_user("admin@example.test", Role.ADMIN)
    target = make_user("target@example.test")
    other = make_user("other@example.test")
    auth = headers(client, "admin@example.test")

    response = client.patch(
        f"/api/v1/users/{target}",
        headers=auth,
        json={
            "display_name": "Updated Name",
            "email": "updated@example.test",
            "role": "editor",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["display_name"] == "Updated Name"
    assert body["email"] == "updated@example.test"
    assert body["role"] == "editor"
    assert "password" not in response.text.lower()

    duplicate = client.patch(
        f"/api/v1/users/{target}",
        headers=auth,
        json={"email": "other@example.test"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "user_exists"

    for payload in (
        {},
        {"status": 0},
        {"password_hash": "must-not-change"},
        {"password": "must-not-change"},
        {"role": "owner"},
    ):
        rejected = client.patch(
            f"/api/v1/users/{target}", headers=auth, json=payload
        )
        assert rejected.status_code == 422, (payload, rejected.text)


def test_only_admin_can_manage_users(client):
    make_user("editor@example.test", Role.EDITOR)
    make_user("viewer@example.test", Role.VIEWER)
    target = make_user("target@example.test")
    operations = [
        ("get", "/api/v1/users", None),
        (
            "post",
            "/api/v1/users",
            {
                "email": "new@example.test",
                "display_name": "New",
                "password": PASSWORD,
            },
        ),
        ("get", f"/api/v1/users/{target}", None),
        (
            "patch",
            f"/api/v1/users/{target}",
            {"display_name": "Changed"},
        ),
        ("post", f"/api/v1/users/{target}/disable", None),
        ("post", f"/api/v1/users/{target}/enable", None),
        (
            "post",
            f"/api/v1/users/{target}/reset-password",
            {"new_password": NEW_PASSWORD},
        ),
    ]

    for email in ("editor@example.test", "viewer@example.test"):
        auth = headers(client, email)
        for method, path, payload in operations:
            response = client.request(
                method, path, headers=auth, json=payload
            )
            assert response.status_code == 403, (email, method, path, response.text)
            assert response.json()["detail"] == "forbidden"

    assert client.get("/api/v1/users").status_code == 401


def test_disable_revokes_sessions_and_enable_starts_fresh(client):
    make_user("admin@example.test", Role.ADMIN)
    target = make_user("target@example.test")
    auth = headers(client, "admin@example.test")

    with TestClient(create_app()) as target_client:
        login_response = login(target_client, "target@example.test")
        assert login_response.status_code == 200
        target_access = {
            "Authorization": f"Bearer {login_response.json()['access_token']}"
        }
        csrf = target_client.cookies.get("eval_csrf_token")

        disabled = client.post(
            f"/api/v1/users/{target}/disable", headers=auth
        )
        assert disabled.status_code == 200
        assert disabled.json()["status"] == 0

        me = target_client.get("/api/v1/auth/me", headers=target_access)
        assert me.status_code == 401
        assert me.json()["detail"] == "account_disabled"

        refreshed = target_client.post(
            "/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf}
        )
        assert refreshed.status_code == 401
        assert refreshed.json()["detail"] == "invalid_refresh_token"

        with TestClient(create_app()) as login_client:
            blocked = login(login_client, "target@example.test")
            assert blocked.status_code == 401
            assert blocked.json()["detail"] == "invalid_credentials"

        rows = query(
            "SELECT revoked_at FROM platform_refresh_token WHERE user_id = %s",
            (target,),
        )
        assert len(rows) == 1
        assert rows[0][0] is not None

        again = client.post(f"/api/v1/users/{target}/disable", headers=auth)
        assert again.status_code == 409
        assert again.json()["detail"] == "invalid_status_transition"

        enabled = client.post(f"/api/v1/users/{target}/enable", headers=auth)
        assert enabled.status_code == 200
        assert enabled.json()["status"] == 1

        still_revoked = target_client.post(
            "/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf}
        )
        assert still_revoked.status_code == 401

        with TestClient(create_app()) as login_client:
            newly_enabled = login(login_client, "target@example.test")
            assert newly_enabled.status_code == 200

        already_enabled = client.post(
            f"/api/v1/users/{target}/enable", headers=auth
        )
        assert already_enabled.status_code == 409
        assert already_enabled.json()["detail"] == "invalid_status_transition"


def test_password_reset_revokes_only_target_refresh_tokens(client):
    make_user("admin@example.test", Role.ADMIN)
    target = make_user("target@example.test")
    other = make_user("other@example.test")
    auth = headers(client, "admin@example.test")

    with TestClient(create_app()) as target_client:
        assert login(target_client, "target@example.test").status_code == 200
        target_access = headers(target_client, "target@example.test")
        target_csrf = target_client.cookies.get("eval_csrf_token")
        with TestClient(create_app()) as other_client:
            assert login(other_client, "other@example.test").status_code == 200
            other_csrf = other_client.cookies.get("eval_csrf_token")

            reset = client.post(
                f"/api/v1/users/{target}/reset-password",
                headers=auth,
                json={"new_password": NEW_PASSWORD},
            )
            assert reset.status_code == 204

            old_refresh = target_client.post(
                "/api/v1/auth/refresh", headers={"X-CSRF-Token": target_csrf}
            )
            assert old_refresh.status_code == 401
            rows_after_reset = query(
                "SELECT revoked_at FROM platform_refresh_token WHERE user_id = %s",
                (target,),
            )
            assert rows_after_reset
            assert all(row[0] is not None for row in rows_after_reset)
            target_row = query(
                "SELECT password_hash FROM platform_user WHERE id = %s",
                (target,),
            )
            assert target_row[0][0].startswith("$argon2id$")
            assert verify_password(target_row[0][0], NEW_PASSWORD)

            with TestClient(create_app()) as login_client:
                assert login(
                    login_client,
                    "target@example.test",
                    PASSWORD,
                ).status_code == 401
                assert login(
                    login_client,
                    "target@example.test",
                    NEW_PASSWORD,
                ).status_code == 200

            other_refresh = other_client.post(
                "/api/v1/auth/refresh", headers={"X-CSRF-Token": other_csrf}
            )
            assert other_refresh.status_code == 200
            target_me = target_client.get(
                "/api/v1/auth/me", headers=target_access
            )
            assert target_me.status_code == 200
            assert target_me.json()["id"] == target

            rows = query(
                "SELECT revoked_at FROM platform_refresh_token WHERE user_id = %s",
                (target,),
            )
            assert len(rows) > len(rows_after_reset)
            assert all(row[0] is not None for row in rows_after_reset)
            other_rows = query(
                "SELECT revoked_at FROM platform_refresh_token WHERE user_id = %s",
                (other,),
            )
            assert any(row[0] is None for row in other_rows)


def test_role_change_is_immediate_for_existing_access_token(client):
    make_user("admin@example.test", Role.ADMIN)
    editor = make_user("editor@example.test", Role.EDITOR)
    auth = headers(client, "admin@example.test")
    editor_access = headers(client, "editor@example.test")

    demoted = client.patch(
        f"/api/v1/users/{editor}",
        headers=auth,
        json={"role": "viewer"},
    )
    assert demoted.status_code == 200
    me = client.get("/api/v1/auth/me", headers=editor_access)
    assert me.status_code == 200
    assert me.json()["role"] == "viewer"
    denied = client.get("/api/v1/users", headers=editor_access)
    assert denied.status_code == 403

    audit = query(
        "SELECT action, detail FROM eval_audit_log "
        "WHERE action = 'user.role_change'"
    )
    assert len(audit) == 1
    detail = audit[0][1]
    assert '"viewer"' in detail
    assert "password" not in detail.lower()


def test_self_and_last_admin_protection_and_no_physical_delete(client):
    admin = make_user("admin@example.test", Role.ADMIN)
    auth = headers(client, "admin@example.test")

    self_disable = client.post(
        f"/api/v1/users/{admin}/disable", headers=auth
    )
    assert self_disable.status_code == 409
    assert self_disable.json()["detail"] == "self_operation_forbidden"

    self_demote = client.patch(
        f"/api/v1/users/{admin}", headers=auth, json={"role": "editor"}
    )
    assert self_demote.status_code == 409
    assert self_demote.json()["detail"] == "self_operation_forbidden"

    deleted = client.delete(f"/api/v1/users/{admin}", headers=auth)
    assert deleted.status_code == 405

    second = client.post(
        "/api/v1/users",
        headers=auth,
        json={
            "email": "second-admin@example.test",
            "display_name": "Second Admin",
            "password": "Second-Admin-Password-42!",
            "role": "admin",
        },
    )
    assert second.status_code == 201
    second_id = second.json()["user_id"]

    with TestClient(create_app()) as second_client:
        second_auth = headers(
            second_client,
            "second-admin@example.test",
            "Second-Admin-Password-42!",
        )
        disable_first = second_client.post(
            f"/api/v1/users/{admin}/disable", headers=second_auth
        )
        assert disable_first.status_code == 200
        assert disable_first.json()["status"] == 0

        second_self_disable = second_client.post(
            f"/api/v1/users/{second_id}/disable", headers=second_auth
        )
        assert second_self_disable.status_code == 409
        second_self_demote = second_client.patch(
            f"/api/v1/users/{second_id}",
            headers=second_auth,
            json={"role": "editor"},
        )
        assert second_self_demote.status_code == 409

        active_admins = query(
            "SELECT id FROM platform_user WHERE role = 'admin' AND status = 1"
        )
        assert {row[0] for row in active_admins} == {second_id}
        still_exists = query("SELECT status FROM platform_user WHERE id = %s", (admin,))
        assert still_exists[0][0] == 0


def test_service_layer_last_admin_guard_for_external_admin_actor():
    make_user("admin@example.test", Role.ADMIN)
    admin = query("SELECT id FROM platform_user WHERE email = 'admin@example.test'")


    service = UserService(get_settings())
    with pytest.raises(LastAdminProtected):
        service.disable_user(
            Identity("external-actor", DEFAULT_WORKSPACE, Role.ADMIN),
            admin[0][0],
        )
    with pytest.raises(LastAdminProtected):
        service.update_user(
            Identity("external-actor", DEFAULT_WORKSPACE, Role.ADMIN),
            admin[0][0],
            role=Role.EDITOR,
        )


def test_audit_records_management_events_without_secrets(client):
    make_user("admin@example.test", Role.ADMIN)
    auth = headers(client, "admin@example.test")
    created = client.post(
        "/api/v1/users",
        headers=auth,
        json={
            "email": "target@example.test",
            "display_name": "Target",
            "password": PASSWORD,
            "role": "viewer",
        },
    )
    assert created.status_code == 201
    target = created.json()["user_id"]

    changed = client.patch(
        f"/api/v1/users/{target}", headers=auth, json={"role": "editor"}
    )
    assert changed.status_code == 200
    assert client.post(f"/api/v1/users/{target}/disable", headers=auth).status_code == 200
    assert client.post(f"/api/v1/users/{target}/enable", headers=auth).status_code == 200
    assert client.post(
        f"/api/v1/users/{target}/reset-password",
        headers=auth,
        json={"new_password": NEW_PASSWORD},
    ).status_code == 204

    rows = query(
        "SELECT action, workspace_id, actor_id, resource_id, detail "
        "FROM eval_audit_log ORDER BY id"
    )
    actions = {row[0] for row in rows}
    assert actions >= {
        "user.create",
        "user.role_change",
        "user.disable",
        "user.enable",
        "user.password_reset",
    }
    assert all(row[1] == DEFAULT_WORKSPACE for row in rows)
    assert all(row[3] == target for row in rows)
    details = " ".join(str(row[4]) for row in rows)
    assert PASSWORD not in details
    assert NEW_PASSWORD not in details
    assert "$argon2id$" not in details
    assert "password_hash" not in details


def test_non_email_account_create_edit_and_login(client):
    make_user("admin@example.test", role=Role.ADMIN)
    auth = headers(client, "admin@example.test")
    created = client.post("/api/v1/users", headers=auth, json={"email": " 测试用户_1 ", "display_name": "测试用户", "password": PASSWORD, "role": "viewer"})
    assert created.status_code == 201, created.text
    assert created.json()["email"] == "测试用户_1"
    assert login(client, "测试用户_1").status_code == 200
    user_id = created.json()["user_id"]
    changed = client.patch(f"/api/v1/users/{user_id}", headers=auth, json={"email": "A"})
    assert changed.status_code == 200, changed.text
    assert login(client, "a").status_code == 200
    assert client.post("/api/v1/users", headers=auth, json={"email": "  ", "display_name": "空账号", "password": PASSWORD, "role": "viewer"}).status_code == 422
