from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from eval_api.main import create_app
from eval_auth.permissions import Role
from eval_auth.security import hash_password
from eval_auth.tokens import create_access_token
from eval_platform.config import get_settings
from eval_storage.connections import build_s3_client
from support import query, require_test_database

pytestmark = pytest.mark.integration

DEFAULT_WORKSPACE = "8945dcbdf7a957b9a91b78344286ea93"
PASSWORD = "Correct-Horse-Battery-42!"
PASSWORD_HASH = hash_password(PASSWORD)
DATASET_TABLES = (
    "eval_dataset_sample",
    "eval_dataset_import_log",
    "eval_dataset_version",
    "eval_dataset",
    "eval_audit_log",
    "platform_refresh_token",
    "platform_user",
    "workspace",
)


def _delete_rows() -> None:
    for table in DATASET_TABLES:
        query(f"DELETE FROM {table}")


def _clear_s3_prefix() -> None:
    settings = get_settings()
    client = build_s3_client(settings)
    prefix = settings.dataset_storage_prefix.rstrip("/") + "/"
    token = None
    while True:
        kwargs = {"Bucket": settings.s3_bucket, "Prefix": prefix}
        if token:
            kwargs["ContinuationToken"] = token
        page = client.list_objects_v2(**kwargs)
        for item in page.get("Contents", []):
            client.delete_object(Bucket=settings.s3_bucket, Key=item["Key"])
        if not page.get("IsTruncated"):
            break
        token = page.get("NextContinuationToken")


def _s3_keys() -> set[str]:
    settings = get_settings()
    client = build_s3_client(settings)
    prefix = settings.dataset_storage_prefix.rstrip("/") + "/"
    page = client.list_objects_v2(Bucket=settings.s3_bucket, Prefix=prefix)
    return {item["Key"] for item in page.get("Contents", [])}


@pytest.fixture(autouse=True)
def dataset_database(ensure_schema):
    require_test_database()
    _clear_s3_prefix()
    _delete_rows()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    query(
        "INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
        "VALUES (%s, 'Default Workspace', 'default', 1, %s, %s)",
        (DEFAULT_WORKSPACE, now, now),
    )
    yield
    _clear_s3_prefix()
    _delete_rows()


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def make_user(
    email: str,
    role: Role = Role.VIEWER,
    workspace_id: str = DEFAULT_WORKSPACE,
) -> str:
    user_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    query(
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
            email.split("@")[0],
            PASSWORD_HASH,
            role.value,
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


def auth(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def token_headers(user_id: str, workspace_id: str, role: Role) -> dict[str, str]:
    token = create_access_token(get_settings(), user_id, workspace_id, role)
    return {"Authorization": f"Bearer {token}"}


def create_dataset(client: TestClient, headers: dict[str, str], name: str) -> dict:
    response = client.post(
        "/api/v1/datasets",
        headers=headers,
        json={"name": name, "description": "acceptance data"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def upload(
    client: TestClient,
    headers: dict[str, str],
    dataset_id: str,
    file_name: str,
    content: bytes,
    comment: str | None = None,
):
    data = {"comment": comment} if comment is not None else None
    return client.post(
        f"/api/v1/datasets/{dataset_id}/versions",
        headers=headers,
        files={"file": (file_name, content, "application/octet-stream")},
        data=data,
    )


def test_dataset_crud_soft_delete_audit_and_permissions(client):
    admin = make_user("admin@example.test", Role.ADMIN)
    make_user("editor@example.test", Role.EDITOR)
    make_user("viewer@example.test", Role.VIEWER)
    admin_headers = auth(client, "admin@example.test")
    editor_headers = auth(client, "editor@example.test")
    viewer_headers = auth(client, "viewer@example.test")

    dataset = create_dataset(client, admin_headers, "客服评测集")
    dataset_id = dataset["dataset_id"]
    assert len(dataset_id) == 32
    assert dataset["latest_version_no"] == 0
    assert dataset["dataset_hash"] is None
    assert "workspace_id" not in dataset

    listed = client.get("/api/v1/datasets", headers=viewer_headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["name"] == "客服评测集"

    created_by_viewer = client.post(
        "/api/v1/datasets", headers=viewer_headers, json={"name": "forbidden"}
    )
    assert created_by_viewer.status_code == 403
    duplicate = client.post(
        "/api/v1/datasets", headers=editor_headers, json={"name": "客服评测集"}
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "dataset_exists"

    patched = client.patch(
        f"/api/v1/datasets/{dataset_id}",
        headers=editor_headers,
        json={"name": "客服评测集-v2"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "客服评测集-v2"
    put = client.put(
        f"/api/v1/datasets/{dataset_id}",
        headers=editor_headers,
        json={"description": "updated description"},
    )
    assert put.status_code == 200, put.text
    assert put.json()["description"] == "updated description"

    deleted = client.delete(f"/api/v1/datasets/{dataset_id}", headers=editor_headers)
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/datasets/{dataset_id}", headers=admin_headers).status_code == 404
    assert client.get("/api/v1/datasets", headers=admin_headers).json()["total"] == 0
    assert client.delete(
        f"/api/v1/datasets/{dataset_id}", headers=admin_headers
    ).status_code == 404

    recreated = create_dataset(client, editor_headers, "客服评测集-v2")
    assert recreated["dataset_id"] != dataset_id
    audit_actions = [
        row[0]
        for row in query(
            "SELECT action FROM eval_audit_log WHERE resource_type = 'eval_dataset' "
            "AND resource_id = %s ORDER BY id",
            (dataset_id,),
        )
    ]
    assert audit_actions == ["dataset.create", "dataset.update", "dataset.update", "dataset.delete"]
    assert admin


def test_jsonl_import_creates_immutable_versions_samples_and_hash(client):
    make_user("admin@example.test", Role.ADMIN)
    headers = auth(client, "admin@example.test")
    dataset = create_dataset(client, headers, "jsonl-dataset")
    dataset_id = dataset["dataset_id"]
    content = (
        b'{"sample_id":"q1","question":"2+2?","answer":"4",'
        b'"context":["math"],"additional_metadata":{"lang":"en"}}\n'
        b'{"input":"Capital of France?","expected_output":"Paris",'
        b'"gold_chunk_ids":["chunk-1"]}\n'
    )

    response = upload(client, headers, dataset_id, "cases.jsonl", content, "first")
    assert response.status_code == 201, response.text
    version = response.json()
    assert version["version_no"] == 1
    assert version["file_format"] == "jsonl"
    assert version["file_size"] == len(content)
    assert len(version["file_hash"]) == 64
    assert version["dataset_hash"].startswith("sha256:")
    assert len(version["dataset_hash"]) == 71
    assert version["total_rows"] == version["valid_rows"] == 2
    assert version["invalid_rows"] == 0
    assert version["comment"] == "first"

    detail = client.get(f"/api/v1/datasets/{dataset_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["sample_count"] == 2
    assert detail.json()["version_count"] == 1
    assert detail.json()["latest_version_no"] == 1
    assert detail.json()["latest_version_id"] == version["version_id"]
    assert detail.json()["dataset_hash"] == version["dataset_hash"]

    hash_response = client.get(f"/api/v1/datasets/{dataset_id}/hash", headers=headers)
    assert hash_response.status_code == 200
    assert hash_response.json() == {
        "dataset_id": dataset_id,
        "latest_version_no": 1,
        "dataset_hash": version["dataset_hash"],
    }

    samples = client.get(
        f"/api/v1/datasets/{dataset_id}/versions/{version['version_id']}/samples",
        headers=headers,
    )
    assert samples.status_code == 200, samples.text
    pages = samples.json()
    assert pages["total"] == 2
    first, second = pages["items"]
    assert first["sample_id"] == "q1"
    assert first["input"] == "2+2?"
    assert first["expected_output"] == "4"
    assert first["context"] == ["math"]
    assert first["additional_metadata"] == {"lang": "en"}
    assert len(first["content_hash"]) == 64
    assert second["sample_id"] == "case-2"
    assert second["additional_metadata"] == {"gold_chunk_ids": ["chunk-1"]}
    alias = client.get(
        f"/api/v1/datasets/{dataset_id}/versions/{version['version_id']}/cases",
        headers=headers,
    )
    assert alias.status_code == 200
    assert alias.json() == pages

    storage_key = query(
        "SELECT storage_key FROM eval_dataset_version WHERE id = %s",
        (version["version_id"],),
    )[0][0]
    assert storage_key.startswith(f"p1.3.3-tests/{DEFAULT_WORKSPACE}/{dataset_id}/v1/")
    stored = build_s3_client(get_settings()).get_object(
        Bucket=get_settings().s3_bucket, Key=storage_key
    )["Body"].read()
    assert stored == content

    second_import = upload(client, headers, dataset_id, "cases.jsonl", content, "again")
    assert second_import.status_code == 201, second_import.text
    assert second_import.json()["version_no"] == 2
    assert second_import.json()["dataset_hash"] == version["dataset_hash"]
    old_version = client.get(
        f"/api/v1/datasets/{dataset_id}/versions/{version['version_id']}",
        headers=headers,
    )
    assert old_version.status_code == 200
    assert old_version.json()["version_no"] == 1
    versions = client.get(
        f"/api/v1/datasets/{dataset_id}/versions", headers=headers
    )
    assert [item["version_no"] for item in versions.json()["items"]] == [2, 1]
    assert versions.json()["total"] == 2


def test_json_and_csv_import_formats(client):
    make_user("admin@example.test", Role.ADMIN)
    headers = auth(client, "admin@example.test")

    json_dataset = create_dataset(client, headers, "json-dataset")
    json_content = (
        '{"cases":[{"sample_id":"j1","input":"JSON question",'
        '"expected_output":"answer","context":[{"id":"c1"}]}]}'
    ).encode()
    json_response = upload(
        client, headers, json_dataset["dataset_id"], "cases.json", json_content
    )
    assert json_response.status_code == 201, json_response.text
    assert json_response.json()["file_format"] == "json"
    assert json_response.json()["total_rows"] == 1
    json_samples = client.get(
        f"/api/v1/datasets/{json_dataset['dataset_id']}/versions/"
        f"{json_response.json()['version_id']}/samples",
        headers=headers,
    ).json()["items"]
    assert json_samples[0]["context"] == [{"id": "c1"}]

    csv_dataset = create_dataset(client, headers, "csv-dataset")
    csv_content = (
        'sample_id,input,expected_output,context,additional_metadata\n'
        'c1,"CSV question","CSV answer","[""a"",""b""]","{""source"":""test""}"\n'
    ).encode()
    csv_response = upload(
        client, headers, csv_dataset["dataset_id"], "cases.csv", csv_content
    )
    assert csv_response.status_code == 201, csv_response.text
    assert csv_response.json()["file_format"] == "csv"
    csv_samples = client.get(
        f"/api/v1/datasets/{csv_dataset['dataset_id']}/versions/"
        f"{csv_response.json()['version_id']}/samples",
        headers=headers,
    ).json()["items"]
    assert csv_samples[0]["sample_id"] == "c1"
    assert csv_samples[0]["input"] == "CSV question"
    assert csv_samples[0]["context"] == ["a", "b"]
    assert csv_samples[0]["additional_metadata"] == {"source": "test"}


def test_invalid_import_is_all_or_nothing_and_logged(client):
    make_user("admin@example.test", Role.ADMIN)
    headers = auth(client, "admin@example.test")
    dataset = create_dataset(client, headers, "invalid-dataset")
    dataset_id = dataset["dataset_id"]
    invalid = (
        b'{"sample_id":"ok","input":"valid"}\n'
        b'{"sample_id":"bad","input":""}\n'
    )

    response = upload(client, headers, dataset_id, "cases.jsonl", invalid)
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_dataset_import"
    assert detail["errors"] == [
        {"line": 2, "field": "input", "reason": "input must be a non-empty string"}
    ]
    assert client.get(
        f"/api/v1/datasets/{dataset_id}/versions", headers=headers
    ).json()["total"] == 0
    assert client.get(
        f"/api/v1/datasets/{dataset_id}", headers=headers
    ).json()["sample_count"] == 0
    logs = query(
        "SELECT status, version_id, file_name FROM eval_dataset_import_log "
        "WHERE dataset_id = %s ORDER BY created_at",
        (dataset_id,),
    )
    assert logs == [("failed", None, "cases.jsonl")]
    assert _s3_keys() == set()

    unsupported = upload(client, headers, dataset_id, "cases.txt", b"not supported")
    assert unsupported.status_code == 422
    assert unsupported.json()["detail"] == "unsupported_file_format"
    duplicate_ids = upload(
        client,
        headers,
        dataset_id,
        "duplicate.jsonl",
        b'{"sample_id":"same","input":"a"}\n{"sample_id":"same","input":"b"}\n',
    )
    assert duplicate_ids.status_code == 422
    assert "duplicate sample_id" in duplicate_ids.json()["detail"]["errors"][0]["reason"]

    valid = upload(client, headers, dataset_id, "cases.jsonl", b'{"input":"later"}\n')
    assert valid.status_code == 201, valid.text
    assert valid.json()["version_no"] == 1
    assert len(_s3_keys()) == 1


def test_workspace_isolation_and_auth_required(client):
    make_user("admin@example.test", Role.ADMIN)
    make_user("viewer@example.test", Role.VIEWER)
    other_workspace = make_workspace("other")
    other_user_id = make_user(
        "other-admin@example.test", Role.ADMIN, workspace_id=other_workspace
    )
    admin_headers = auth(client, "admin@example.test")
    viewer_headers = auth(client, "viewer@example.test")
    other_headers = token_headers(other_user_id, other_workspace, Role.ADMIN)

    other_dataset = create_dataset(client, other_headers, "private-dataset")
    default_list = client.get("/api/v1/datasets", headers=admin_headers)
    assert default_list.status_code == 200
    assert default_list.json()["items"] == []
    assert client.get(
        f"/api/v1/datasets/{other_dataset['dataset_id']}", headers=admin_headers
    ).status_code == 404
    assert upload(
        client, admin_headers, other_dataset["dataset_id"], "x.jsonl", b'{"input":"x"}\n'
    ).status_code == 404
    assert client.get("/api/v1/datasets").status_code == 401

    own = create_dataset(client, admin_headers, "own-dataset")
    assert upload(
        client, viewer_headers, own["dataset_id"], "x.jsonl", b'{"input":"x"}\n'
    ).status_code == 403
    assert client.delete(
        f"/api/v1/datasets/{own['dataset_id']}", headers=viewer_headers
    ).status_code == 403


def test_pagination_search_and_hash_without_versions(client):
    make_user("admin@example.test", Role.ADMIN)
    headers = auth(client, "admin@example.test")
    for name in ("alpha", "beta", "gamma"):
        create_dataset(client, headers, name)

    first_page = client.get(
        "/api/v1/datasets", headers=headers, params={"page": 1, "page_size": 2}
    )
    assert first_page.status_code == 200
    assert first_page.json()["total"] == 3
    assert first_page.json()["pages"] == 2
    assert len(first_page.json()["items"]) == 2
    searched = client.get(
        "/api/v1/datasets", headers=headers, params={"query": "BET"}
    )
    assert [item["name"] for item in searched.json()["items"]] == ["beta"]

    dataset_id = first_page.json()["items"][0]["dataset_id"]
    hash_response = client.get(f"/api/v1/datasets/{dataset_id}/hash", headers=headers)
    assert hash_response.status_code == 200
    assert hash_response.json()["dataset_hash"] is None
    assert hash_response.json()["latest_version_no"] == 0
