"""Workspace-scoped dataset CRUD, versioning and file import service."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymysql
from botocore.exceptions import BotoCoreError, ClientError

from eval_auth.identity import Identity
from eval_auth.permissions import WorkspaceAccessDenied
from eval_platform.config import Settings
from eval_storage.connections import build_mysql_database, build_s3_client

from .errors import (
    DatasetError,
    DatasetImportError,
    DatasetNameExists,
    DatasetNotFound,
    FileTooLarge,
    InvalidDataset,
    StorageError,
)
from .importer import ParsedCase, ParsedFile, parse_file, sha256_hex

logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 50 * 1024 * 1024
MAX_SAMPLES_PER_IMPORT = 100_000
CONTENT_TYPES = {
    "jsonl": "application/x-ndjson",
    "json": "application/json",
    "csv": "text/csv",
}

DATASET_COLUMNS = """
    d.id, d.workspace_id, d.name, d.description, d.latest_version_no,
    d.version_count, d.sample_count, d.status, d.created_by,
    d.created_at, d.updated_at, d.deleted_at,
    v.id AS latest_version_id, v.dataset_hash AS dataset_hash
"""

VERSION_COLUMNS = """
    v.id, v.dataset_id, v.workspace_id, v.version_no, v.file_name,
    v.file_format, v.file_hash, v.file_size, v.storage_bucket,
    v.storage_key, v.dataset_hash, v.total_rows, v.valid_rows,
    v.invalid_rows, v.warning_count, v.import_status,
    v.validation_summary, v.comment, v.created_by, v.created_at
"""

SAMPLE_COLUMNS = """
    s.id, s.dataset_id, s.version_id, s.seq, s.sample_id, s.input,
    s.expected_output, s.context, s.additional_metadata, s.raw_json,
    s.warnings, s.content_hash
"""


@dataclass(frozen=True)
class Dataset:
    dataset_id: str
    workspace_id: str
    name: str
    description: str | None
    latest_version_no: int
    version_count: int
    sample_count: int
    status: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    latest_version_id: str | None
    dataset_hash: str | None


@dataclass(frozen=True)
class DatasetPage:
    items: list[Dataset]
    page: int
    page_size: int
    total: int
    pages: int


@dataclass(frozen=True)
class DatasetVersion:
    version_id: str
    dataset_id: str
    workspace_id: str
    version_no: int
    file_name: str
    file_format: str
    file_hash: str
    file_size: int
    storage_bucket: str
    storage_key: str
    dataset_hash: str | None
    total_rows: int
    valid_rows: int
    invalid_rows: int
    warning_count: int
    import_status: str
    validation_summary: str | None
    comment: str | None
    created_by: str
    created_at: datetime


@dataclass(frozen=True)
class VersionPage:
    items: list[DatasetVersion]
    page: int
    page_size: int
    total: int
    pages: int


@dataclass(frozen=True)
class DatasetSample:
    sample_id: str
    seq: int
    input: str
    expected_output: str | None
    context: list[Any] | None
    additional_metadata: dict[str, Any] | None
    warnings: list[Any] | None
    content_hash: str | None


@dataclass(frozen=True)
class SamplePage:
    items: list[DatasetSample]
    page: int
    page_size: int
    total: int
    pages: int


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _safe_file_name(file_name: str) -> str:
    name = (file_name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or len(name) > 255:
        raise InvalidDataset("file_name must be 1-255 characters")
    return name


def _decode_json(value: str | None) -> Any:
    if value is None:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


class DatasetService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _db(self):
        return build_mysql_database(self.settings)

    @staticmethod
    def _fetchone(connection, sql: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            if cursor.description is None:
                return None
            columns = [description[0] for description in cursor.description]
            row = cursor.fetchone()
        return dict(zip(columns, row)) if row else None

    @staticmethod
    def _fetchall(connection, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            columns = [description[0] for description in cursor.description]
            rows = cursor.fetchall()
        return [dict(zip(columns, row)) for row in rows]

    @staticmethod
    def _dataset_from_row(row: dict[str, Any]) -> Dataset:
        return Dataset(
            dataset_id=str(row["id"]),
            workspace_id=str(row["workspace_id"]),
            name=str(row["name"]),
            description=row["description"],
            latest_version_no=int(row["latest_version_no"]),
            version_count=int(row["version_count"]),
            sample_count=int(row["sample_count"]),
            status=int(row["status"]),
            created_by=str(row["created_by"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            latest_version_id=row["latest_version_id"],
            dataset_hash=row["dataset_hash"],
        )

    @staticmethod
    def _version_from_row(row: dict[str, Any]) -> DatasetVersion:
        return DatasetVersion(
            version_id=str(row["id"]),
            dataset_id=str(row["dataset_id"]),
            workspace_id=str(row["workspace_id"]),
            version_no=int(row["version_no"]),
            file_name=str(row["file_name"]),
            file_format=str(row["file_format"]),
            file_hash=str(row["file_hash"]),
            file_size=int(row["file_size"]),
            storage_bucket=str(row["storage_bucket"]),
            storage_key=str(row["storage_key"]),
            dataset_hash=row["dataset_hash"],
            total_rows=int(row["total_rows"]),
            valid_rows=int(row["valid_rows"]),
            invalid_rows=int(row["invalid_rows"]),
            warning_count=int(row["warning_count"]),
            import_status=str(row["import_status"]),
            validation_summary=row["validation_summary"],
            comment=row["comment"],
            created_by=str(row["created_by"]),
            created_at=row["created_at"],
        )

    @staticmethod
    def _sample_from_row(row: dict[str, Any]) -> DatasetSample:
        return DatasetSample(
            sample_id=str(row["sample_id"]),
            seq=int(row["seq"]),
            input=str(row["input"]),
            expected_output=row["expected_output"],
            context=_decode_json(row["context"]),
            additional_metadata=_decode_json(row["additional_metadata"]),
            warnings=_decode_json(row["warnings"]),
            content_hash=row["content_hash"],
        )

    def _dataset_select(self, suffix: str = "") -> str:
        return f"""
            SELECT {DATASET_COLUMNS}
            FROM eval_dataset d
            LEFT JOIN eval_dataset_version v
              ON v.dataset_id = d.id AND v.version_no = d.latest_version_no
            WHERE d.workspace_id = %s AND d.deleted_at IS NULL {suffix}
        """

    def _select_dataset(
        self,
        connection,
        dataset_id: str,
        workspace_id: str,
        lock: bool = False,
    ) -> Dataset:
        suffix = "FOR UPDATE" if lock else ""
        row = self._fetchone(
            connection,
            self._dataset_select("AND d.id = %s " + suffix),
            (workspace_id, dataset_id),
        )
        if row is None:
            raise DatasetNotFound()
        return self._dataset_from_row(row)

    def _workspace(self, connection, workspace_id: str) -> None:
        row = self._fetchone(
            connection,
            "SELECT id FROM workspace WHERE id = %s AND status = 1 LIMIT 1",
            (workspace_id,),
        )
        if row is None:
            raise WorkspaceAccessDenied()

    @staticmethod
    def _validate_name(name: str) -> str:
        value = (name or "").strip()
        if not 1 <= len(value) <= 128:
            raise InvalidDataset("name must be 1-128 characters")
        return value

    @staticmethod
    def _validate_description(description: str | None) -> str | None:
        if description is None:
            return None
        value = description.strip()
        if len(value) > 512:
            raise InvalidDataset("description must be at most 512 characters")
        return value or None

    @staticmethod
    def _audit(
        connection,
        identity: Identity,
        action: str,
        dataset_id: str,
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
                     resource_id, detail, ip, user_agent, created_at)
                VALUES (%s, %s, 'user', %s, 'eval_dataset', %s, %s, %s, %s, %s)
                """,
                (
                    identity.workspace_id,
                    identity.user_id,
                    action,
                    dataset_id,
                    json.dumps(detail, ensure_ascii=False, separators=(",", ":")),
                    (ip or "")[:64] or None,
                    (user_agent or "")[:255] or None,
                    now,
                ),
            )

    def create_dataset(
        self,
        identity: Identity,
        name: str,
        description: str | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> Dataset:
        value = self._validate_name(name)
        description = self._validate_description(description)
        now = _now()
        dataset_id = uuid.uuid4().hex
        self._persist_create(
            identity, dataset_id, value, description, now, ip, user_agent
        )
        return Dataset(
            dataset_id=dataset_id,
            workspace_id=identity.workspace_id,
            name=value,
            description=description,
            latest_version_no=0,
            version_count=0,
            sample_count=0,
            status=1,
            created_by=identity.user_id,
            created_at=now,
            updated_at=now,
            latest_version_id=None,
            dataset_hash=None,
        )

    def _persist_create(
        self,
        identity: Identity,
        dataset_id: str,
        name: str,
        description: str | None,
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        with self._db().connection() as connection:
            connection.begin()
            try:
                self._workspace(connection, identity.workspace_id)
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO eval_dataset
                            (id, workspace_id, name, description, latest_version_no,
                             version_count, sample_count, status, created_by,
                             created_at, updated_at)
                        VALUES (%s, %s, %s, %s, 0, 0, 0, 1, %s, %s, %s)
                        """,
                        (
                            dataset_id, identity.workspace_id, name, description,
                            identity.user_id, now, now,
                        ),
                    )
                self._audit(
                    connection, identity, "dataset.create", dataset_id,
                    {"name": name}, now, ip, user_agent,
                )
                connection.commit()
            except pymysql.err.IntegrityError as exc:
                connection.rollback()
                raise DatasetNameExists() from exc
            except Exception:
                connection.rollback()
                raise

    def list_datasets(
        self, identity: Identity, page: int, page_size: int, query: str | None = None
    ) -> DatasetPage:
        conditions = ["d.deleted_at IS NULL"]
        params: list[Any] = [identity.workspace_id]
        if query:
            conditions.append("d.name LIKE %s")
            params.append(f"%{query.strip()}%")
        where = " AND ".join(conditions)
        with self._db().connection() as connection:
            total_row = self._fetchone(
                connection,
                f"SELECT COUNT(*) AS total FROM eval_dataset d "
                f"WHERE d.workspace_id = %s AND {where}",
                tuple(params),
            )
            rows = self._fetchall(
                connection,
                self._dataset_select(
                    f"AND {where} ORDER BY d.updated_at DESC, d.id DESC "
                    "LIMIT %s OFFSET %s"
                ),
                tuple(params + [page_size, (page - 1) * page_size]),
            )
        total = int(total_row["total"] if total_row else 0)
        return DatasetPage(
            items=[self._dataset_from_row(row) for row in rows],
            page=page,
            page_size=page_size,
            total=total,
            pages=(total + page_size - 1) // page_size,
        )

    def get_dataset(self, identity: Identity, dataset_id: str) -> Dataset:
        with self._db().connection() as connection:
            return self._select_dataset(connection, dataset_id, identity.workspace_id)

    def update_dataset(
        self,
        identity: Identity,
        dataset_id: str,
        name: str | None = None,
        description: str | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> Dataset:
        now = _now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                current = self._select_dataset(
                    connection, dataset_id, identity.workspace_id, lock=True
                )
                updates, changes = self._plan_update(current, name, description)
                if updates:
                    self._apply_update(
                        connection, identity, current.dataset_id, updates,
                        changes, now, ip, user_agent,
                    )
                connection.commit()
            except pymysql.err.IntegrityError as exc:
                connection.rollback()
                raise DatasetNameExists() from exc
            except Exception:
                connection.rollback()
                raise
        return self.get_dataset(identity, dataset_id)

    def _plan_update(
        self,
        current: Dataset,
        name: str | None,
        description: str | None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        updates: dict[str, Any] = {}
        changes: dict[str, Any] = {}
        if name is not None:
            value = self._validate_name(name)
            if value != current.name:
                updates["name"] = value
                changes["name"] = {"from": current.name, "to": value}
        if description is not None:
            value = self._validate_description(description)
            if value != current.description:
                updates["description"] = value
                changes["description"] = {
                    "from": current.description,
                    "to": value,
                }
        return updates, changes

    def _apply_update(
        self,
        connection,
        identity: Identity,
        dataset_id: str,
        updates: dict[str, Any],
        changes: dict[str, Any],
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        columns = ", ".join(f"{key} = %s" for key in updates)
        values = list(updates.values()) + [now, dataset_id, identity.workspace_id]
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE eval_dataset SET {columns}, updated_at = %s "
                "WHERE id = %s AND workspace_id = %s",
                tuple(values),
            )
        self._audit(
            connection, identity, "dataset.update", dataset_id,
            {"changes": changes}, now, ip, user_agent,
        )

    def delete_dataset(
        self,
        identity: Identity,
        dataset_id: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        now = _now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                current = self._select_dataset(
                    connection, dataset_id, identity.workspace_id, lock=True
                )
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE eval_dataset SET status = 0, deleted_at = %s, "
                        "updated_at = %s WHERE id = %s AND workspace_id = %s",
                        (now, now, dataset_id, identity.workspace_id),
                    )
                self._audit(
                    connection,
                    identity,
                    "dataset.delete",
                    dataset_id,
                    {"name": current.name, "soft_delete": True},
                    now,
                    ip,
                    user_agent,
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def get_hash(self, identity: Identity, dataset_id: str) -> tuple[int, str | None]:
        dataset = self.get_dataset(identity, dataset_id)
        return dataset.latest_version_no, dataset.dataset_hash

    def list_versions(
        self, identity: Identity, dataset_id: str, page: int, page_size: int
    ) -> VersionPage:
        self.get_dataset(identity, dataset_id)
        with self._db().connection() as connection:
            total_row = self._fetchone(
                connection,
                "SELECT COUNT(*) AS total FROM eval_dataset_version "
                "WHERE dataset_id = %s AND workspace_id = %s",
                (dataset_id, identity.workspace_id),
            )
            rows = self._fetchall(
                connection,
                f"SELECT {VERSION_COLUMNS} FROM eval_dataset_version v "
                "WHERE v.dataset_id = %s AND v.workspace_id = %s "
                "ORDER BY v.version_no DESC LIMIT %s OFFSET %s",
                (
                    dataset_id,
                    identity.workspace_id,
                    page_size,
                    (page - 1) * page_size,
                ),
            )
        total = int(total_row["total"] if total_row else 0)
        return VersionPage(
            items=[self._version_from_row(row) for row in rows],
            page=page,
            page_size=page_size,
            total=total,
            pages=(total + page_size - 1) // page_size,
        )

    def _select_version(
        self, connection, dataset_id: str, version_id: str, workspace_id: str
    ) -> DatasetVersion:
        row = self._fetchone(
            connection,
            f"""
            SELECT {VERSION_COLUMNS}
            FROM eval_dataset_version v
            JOIN eval_dataset d ON d.id = v.dataset_id
            WHERE v.dataset_id = %s AND v.id = %s AND v.workspace_id = %s
              AND d.workspace_id = %s AND d.deleted_at IS NULL
            LIMIT 1
            """,
            (dataset_id, version_id, workspace_id, workspace_id),
        )
        if row is None:
            raise DatasetNotFound("version not found")
        return self._version_from_row(row)

    def get_version(
        self, identity: Identity, dataset_id: str, version_id: str
    ) -> DatasetVersion:
        with self._db().connection() as connection:
            return self._select_version(
                connection, dataset_id, version_id, identity.workspace_id
            )

    def list_samples(
        self,
        identity: Identity,
        dataset_id: str,
        version_id: str,
        page: int,
        page_size: int,
    ) -> SamplePage:
        self.get_version(identity, dataset_id, version_id)
        with self._db().connection() as connection:
            total_row = self._fetchone(
                connection,
                "SELECT COUNT(*) AS total FROM eval_dataset_sample "
                "WHERE version_id = %s AND dataset_id = %s AND workspace_id = %s",
                (version_id, dataset_id, identity.workspace_id),
            )
            rows = self._fetchall(
                connection,
                f"SELECT {SAMPLE_COLUMNS} FROM eval_dataset_sample s "
                "WHERE s.version_id = %s AND s.dataset_id = %s "
                "AND s.workspace_id = %s ORDER BY s.seq ASC LIMIT %s OFFSET %s",
                (
                    version_id,
                    dataset_id,
                    identity.workspace_id,
                    page_size,
                    (page - 1) * page_size,
                ),
            )
        total = int(total_row["total"] if total_row else 0)
        return SamplePage(
            items=[self._sample_from_row(row) for row in rows],
            page=page,
            page_size=page_size,
            total=total,
            pages=(total + page_size - 1) // page_size,
        )

    def import_file(
        self,
        identity: Identity,
        dataset_id: str,
        file_name: str,
        data: bytes,
        comment: str | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> DatasetVersion:
        self.get_dataset(identity, dataset_id)
        safe_name = _safe_file_name(file_name)
        if len(data) > MAX_FILE_SIZE:
            raise FileTooLarge()
        if comment is not None:
            comment = comment.strip() or None
            if len(comment or "") > 512:
                raise InvalidDataset("comment must be at most 512 characters")
        file_hash = sha256_hex(data)
        try:
            parsed = parse_file(safe_name, data)
        except DatasetImportError as exc:
            self._record_failure(
                identity, dataset_id, safe_name, file_hash, len(data), exc
            )
            raise
        if len(parsed.cases) > MAX_SAMPLES_PER_IMPORT:
            raise InvalidDataset(
                f"a version may contain at most {MAX_SAMPLES_PER_IMPORT} samples"
            )
        return self._commit_import(
            identity, dataset_id, safe_name, file_hash, data, parsed, comment, ip,
            user_agent,
        )

    def _commit_import(
        self,
        identity: Identity,
        dataset_id: str,
        file_name: str,
        file_hash: str,
        data: bytes,
        parsed: ParsedFile,
        comment: str | None,
        ip: str | None,
        user_agent: str | None,
    ) -> DatasetVersion:
        version_id = uuid.uuid4().hex
        uploaded_key: str | None = None
        now = _now()
        with self._db().connection() as connection:
            connection.begin()
            try:
                dataset = self._select_dataset(
                    connection, dataset_id, identity.workspace_id, lock=True
                )
                version_no = dataset.latest_version_no + 1
                key = self._storage_key(
                    identity.workspace_id, dataset_id, version_no, file_name,
                    file_hash,
                )
                self._put_object(key, data, parsed.file_format)
                uploaded_key = key
                version = self._persist_version(
                    connection, identity, dataset_id, version_id, version_no,
                    file_name, file_hash, data, parsed, key, comment, now, ip,
                    user_agent,
                )
                connection.commit()
            except Exception as exc:
                connection.rollback()
                if uploaded_key:
                    self._delete_object(uploaded_key)
                self._raise_import_error(
                    identity, dataset_id, file_name, file_hash, len(data), exc
                )
        return version

    def _persist_version(
        self,
        connection,
        identity: Identity,
        dataset_id: str,
        version_id: str,
        version_no: int,
        file_name: str,
        file_hash: str,
        data: bytes,
        parsed: ParsedFile,
        key: str,
        comment: str | None,
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> DatasetVersion:
        version = self._insert_version(
            connection, identity, dataset_id, version_id, version_no, file_name,
            file_hash, data, parsed, key, comment, now,
        )
        sample_count = len(parsed.cases)
        self._insert_samples(
            connection, identity, dataset_id, version_id, parsed.cases
        )
        self._update_after_import(
            connection, identity.workspace_id, dataset_id, version_no,
            sample_count, now,
        )
        self._insert_log(
            connection, identity, dataset_id, version_id, file_name, file_hash,
            len(data), "success", "imported",
            {"version_no": version_no, "sample_count": sample_count}, now,
        )
        self._audit(
            connection, identity, "dataset.import", dataset_id,
            {"version_id": version_id, "version_no": version_no,
             "sample_count": sample_count},
            now, ip, user_agent,
        )
        return version

    def _raise_import_error(
        self,
        identity: Identity,
        dataset_id: str,
        file_name: str,
        file_hash: str,
        file_size: int,
        exc: Exception,
    ) -> None:
        self._record_failure(
            identity, dataset_id, file_name, file_hash, file_size, exc
        )
        if isinstance(exc, DatasetError):
            raise exc
        if isinstance(exc, (BotoCoreError, ClientError)):
            raise StorageError() from exc
        raise exc

    def _storage_key(
        self,
        workspace_id: str,
        dataset_id: str,
        version_no: int,
        file_name: str,
        file_hash: str,
    ) -> str:
        prefix = self.settings.dataset_storage_prefix.strip().strip("/")
        suffix = Path(file_name).suffix.lower()
        return f"{prefix}/{workspace_id}/{dataset_id}/v{version_no}/{file_hash}{suffix}"

    def _put_object(self, key: str, data: bytes, file_format: str) -> None:
        try:
            build_s3_client(self.settings).put_object(
                Bucket=self.settings.s3_bucket,
                Key=key,
                Body=data,
                ContentType=CONTENT_TYPES[file_format],
            )
        except (BotoCoreError, ClientError) as exc:
            raise StorageError("could not store dataset file") from exc

    def _delete_object(self, key: str) -> None:
        try:
            build_s3_client(self.settings).delete_object(
                Bucket=self.settings.s3_bucket, Key=key
            )
        except (BotoCoreError, ClientError):
            logger.warning("failed to clean up dataset object %s", key)

    def _insert_version(
        self,
        connection,
        identity: Identity,
        dataset_id: str,
        version_id: str,
        version_no: int,
        file_name: str,
        file_hash: str,
        data: bytes,
        parsed: ParsedFile,
        key: str,
        comment: str | None,
        now: datetime,
    ) -> DatasetVersion:
        summary_json = _version_summary(parsed)
        self._insert_version_row(
            connection, identity, dataset_id, version_id, version_no,
            file_name, file_hash, len(data), parsed, key, comment,
            summary_json, now,
        )
        return DatasetVersion(
            version_id=version_id,
            dataset_id=dataset_id,
            workspace_id=identity.workspace_id,
            version_no=version_no,
            file_name=file_name,
            file_format=parsed.file_format,
            file_hash=file_hash,
            file_size=len(data),
            storage_bucket=self.settings.s3_bucket,
            storage_key=key,
            dataset_hash=parsed.dataset_hash,
            total_rows=len(parsed.cases),
            valid_rows=len(parsed.cases),
            invalid_rows=0,
            warning_count=0,
            import_status="success",
            validation_summary=summary_json,
            comment=comment,
            created_by=identity.user_id,
            created_at=now,
        )

    def _insert_version_row(
        self,
        connection,
        identity: Identity,
        dataset_id: str,
        version_id: str,
        version_no: int,
        file_name: str,
        file_hash: str,
        file_size: int,
        parsed: ParsedFile,
        key: str,
        comment: str | None,
        summary_json: str,
        now: datetime,
    ) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO eval_dataset_version
                    (id, dataset_id, workspace_id, version_no, file_name,
                     file_format, file_hash, file_size, storage_bucket,
                     storage_key, dataset_hash, total_rows, valid_rows,
                     invalid_rows, warning_count, import_status,
                     validation_summary, comment, created_by, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, 0, 0, 'success', %s, %s, %s, %s)
                """,
                (
                    version_id, dataset_id, identity.workspace_id, version_no,
                    file_name, parsed.file_format, file_hash, file_size,
                    self.settings.s3_bucket, key, parsed.dataset_hash,
                    len(parsed.cases), len(parsed.cases), summary_json, comment,
                    identity.user_id, now,
                ),
            )

    @staticmethod
    def _insert_samples(
        connection,
        identity: Identity,
        dataset_id: str,
        version_id: str,
        cases: list[ParsedCase],
    ) -> None:
        rows = [
            (
                uuid.uuid4().hex, dataset_id, version_id, identity.workspace_id,
                seq, case.sample_id, case.input, case.expected_output,
                _json_text(case.context), _json_text(case.additional_metadata),
                case.raw_json, None, case.content_hash,
            )
            for seq, case in enumerate(cases, start=1)
        ]
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO eval_dataset_sample
                    (id, dataset_id, version_id, workspace_id, seq, sample_id,
                     input, expected_output, context, additional_metadata,
                     raw_json, warnings, content_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                rows,
            )

    @staticmethod
    def _update_after_import(
        connection,
        workspace_id: str,
        dataset_id: str,
        version_no: int,
        sample_count: int,
        now: datetime,
    ) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE eval_dataset
                SET latest_version_no = %s, version_count = version_count + 1,
                    sample_count = %s, updated_at = %s
                WHERE id = %s AND workspace_id = %s
                """,
                (version_no, sample_count, now, dataset_id, workspace_id),
            )

    @staticmethod
    def _insert_log(
        connection,
        identity: Identity,
        dataset_id: str,
        version_id: str | None,
        file_name: str | None,
        file_hash: str | None,
        file_size: int,
        status: str,
        message: str,
        detail: dict[str, Any],
        now: datetime,
    ) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO eval_dataset_import_log
                    (id, dataset_id, workspace_id, version_id, action,
                     file_name, file_hash, file_size, status, message, detail,
                     created_by, created_at)
                VALUES (%s, %s, %s, %s, 'upload', %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    uuid.uuid4().hex, dataset_id, identity.workspace_id,
                    version_id, (file_name or "")[:255] or None,
                    file_hash, file_size, status, message[:512],
                    json.dumps(detail, ensure_ascii=False, separators=(",", ":")),
                    identity.user_id, now,
                ),
            )

    def _record_failure(
        self,
        identity: Identity,
        dataset_id: str,
        file_name: str,
        file_hash: str,
        file_size: int,
        error: Exception,
    ) -> None:
        detail = error.as_detail() if isinstance(error, DatasetImportError) else {
            "import_status": "failed",
            "error": type(error).__name__,
        }
        try:
            with self._db().connection() as connection:
                connection.begin()
                self._insert_log(
                    connection, identity, dataset_id, None, file_name,
                    file_hash, file_size, "failed", "import failed", detail, _now(),
                )
                connection.commit()
        except Exception:  # failure logging must not mask the original error
            logger.warning("failed to record dataset import failure", exc_info=True)


def _json_text(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _version_summary(parsed: ParsedFile) -> str:
    return json.dumps(
        {
            "file_format": parsed.file_format,
            "total_rows": len(parsed.cases),
            "valid_rows": len(parsed.cases),
            "invalid_rows": 0,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )

