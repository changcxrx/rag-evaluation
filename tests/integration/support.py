from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pymysql
import pytest

from eval_platform.config import Settings, get_settings

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_TABLES = {
    "schema_migration",
    "workspace",
    "platform_user",
    "platform_api_key",
    "platform_refresh_token",
    "eval_target",
    "eval_target_credential",
    "eval_target_snapshot",
    "eval_dataset",
    "eval_dataset_version",
    "eval_dataset_sample",
    "eval_dataset_import_log",
    "eval_run",
    "eval_run_batch",
    "eval_case_result",
    "eval_metric_result",
    "eval_judge_model",
    "eval_worker_credential",
    "eval_audit_log",
    "eval_report",
    "eval_run_comparison",
}


def require_test_database() -> Settings:
    settings = get_settings()
    if not settings.mysql_database.endswith("_test"):
        pytest.fail(
            "integration tests must run against an independent database ending in "
            f"'_test'; current database is {settings.mysql_database!r}"
        )
    return settings


def db_connect(settings: Settings | None = None) -> pymysql.connections.Connection:
    settings = settings or require_test_database()
    connection = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password_value,
        database=settings.mysql_database,
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=settings.mysql_connect_timeout,
    )
    with connection.cursor() as cursor:
        cursor.execute("SET time_zone = '+00:00'")
    return connection


def query(sql: str, params: tuple = (), settings: Settings | None = None) -> list[tuple]:
    connection = db_connect(settings)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return list(cursor.fetchall())
    finally:
        connection.close()


def list_tables() -> set[str]:
    rows = query(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = DATABASE() ORDER BY table_name"
    )
    return {row[0] for row in rows}


def drop_all_tables() -> None:
    require_test_database()
    tables = sorted(list_tables())
    for table in tables:
        if not re.fullmatch(r"[A-Za-z0-9_]+", table):
            pytest.fail(f"unsafe table name returned by information_schema: {table!r}")
    connection = db_connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
            for table in tables:
                cursor.execute(f"DROP TABLE IF EXISTS `{table}`")
            cursor.execute("SET FOREIGN_KEY_CHECKS = 1")
    finally:
        connection.close()


def run_script(
    script: str,
    *args: str,
    migrations_dir: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(ROOT / "scripts" / script), *args]
    if migrations_dir is not None:
        command.extend(["--migrations-dir", str(migrations_dir)])
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def schema_is_current(settings: Settings | None = None) -> bool:
    settings = settings or require_test_database()
    try:
        table_count = query(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()",
            settings=settings,
        )[0][0]
        migration_count = query("SELECT COUNT(*) FROM schema_migration", settings=settings)[0][0]
    except pymysql.MySQLError:
        return False
    return int(table_count) == len(EXPECTED_TABLES) and int(migration_count) == len(
        EXPECTED_TABLES
    )
