#!/usr/bin/env python3
"""Versioned MySQL migration runner for the independent evaluation platform.

Design constraints:
- MySQL DDL auto-commits. This runner never claims transactional rollback.
- Applied files are immutable: a checksum mismatch aborts before any DDL.
- A process may be interrupted after CREATE TABLE but before the bookkeeping row
  is written. On the next run the existing table structure is compared with the
  expected DDL using a session-local temporary table, then registered if equal.
- ``--dry-run`` prints pending SQL and performs no persistent writes.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import pymysql

from eval_platform.config import get_settings

LOCK_NAME = "rag_eval_migrate"
LOCK_TIMEOUT_SECONDS = 30
DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
MIGRATION_FILE_RE = re.compile(r"^(?P<version>\d{4})_(?P<name>[a-z0-9_]+)\.sql$")
CREATE_TABLE_RE = re.compile(
    r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?(?P<table>[A-Za-z0-9_]+)`?",
    re.IGNORECASE,
)
TEMP_VERIFY_TABLE = "__mig_verify"


class MigrationError(RuntimeError):
    """Raised when migration state or SQL is unsafe to continue."""


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    path: Path
    sql: str
    checksum: str


@dataclass(frozen=True)
class AppliedMigration:
    version: str
    name: str
    checksum: str
    applied_at: datetime
    execution_ms: int


def connect() -> pymysql.connections.Connection:
    settings = get_settings()
    connection = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password_value,
        database=settings.mysql_database,
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=settings.mysql_connect_timeout,
        read_timeout=60,
        write_timeout=60,
    )
    with connection.cursor() as cursor:
        cursor.execute("SET time_zone = '+00:00'")
    return connection


def discover_migrations(directory: Path) -> list[Migration]:
    if not directory.is_dir():
        raise MigrationError(f"migrations directory not found: {directory}")

    migrations: list[Migration] = []
    versions: dict[str, Path] = {}
    for path in sorted(directory.glob("*.sql")):
        match = MIGRATION_FILE_RE.match(path.name)
        if not match:
            raise MigrationError(
                f"invalid migration filename: {path.name}; expected NNNN_lower_name.sql"
            )
        version = match.group("version")
        if version in versions:
            raise MigrationError(
                f"duplicate migration version {version}: {versions[version]} and {path}"
            )
        raw = path.read_bytes()
        migrations.append(
            Migration(
                version=version,
                name=match.group("name"),
                path=path,
                sql=raw.decode("utf-8"),
                checksum=hashlib.sha256(raw).hexdigest(),
            )
        )
        versions[version] = path

    if not migrations:
        raise MigrationError(f"no migrations found in {directory}")
    migrations.sort(key=lambda item: item.version)
    if migrations[0].version != "0000":
        raise MigrationError("migration 0000 must create the schema_migration table")
    return migrations


def schema_migration_exists(connection: pymysql.connections.Connection) -> bool:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COUNT(*)
            FROM information_schema.tables
            WHERE table_schema = DATABASE() AND table_name = 'schema_migration'
            """
        )
        return int(cursor.fetchone()[0]) == 1


def table_exists(connection: pymysql.connections.Connection, table: str) -> bool:
    _validate_identifier(table)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COUNT(*)
            FROM information_schema.tables
            WHERE table_schema = DATABASE() AND table_name = %s
            """,
            (table,),
        )
        return int(cursor.fetchone()[0]) == 1


def load_applied(connection: pymysql.connections.Connection) -> dict[str, AppliedMigration]:
    if not schema_migration_exists(connection):
        return {}
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT version, name, checksum, applied_at, execution_ms "
            "FROM schema_migration ORDER BY version"
        )
        rows = cursor.fetchall()
    return {
        row[0]: AppliedMigration(
            version=row[0],
            name=row[1],
            checksum=row[2],
            applied_at=row[3],
            execution_ms=int(row[4]),
        )
        for row in rows
    }


def preflight(
    migrations: Iterable[Migration], applied: dict[str, AppliedMigration]
) -> list[Migration]:
    by_version = {migration.version: migration for migration in migrations}
    for version, record in applied.items():
        migration = by_version.get(version)
        if migration is None:
            raise MigrationError(
                f"database has applied migration {version} ({record.name}) "
                "but the file is absent from the migrations directory"
            )
        if record.checksum != migration.checksum:
            raise MigrationError(
                f"checksum mismatch for migration {version} ({record.name}): "
                f"database={record.checksum} file={migration.checksum}. "
                "Applied migrations are immutable; restore the original file."
            )
    return [migration for migration in migrations if migration.version not in applied]


def extract_table_name(sql: str) -> str | None:
    match = CREATE_TABLE_RE.search(sql)
    if not match:
        return None
    table = match.group("table")
    _validate_identifier(table)
    return table


def _validate_identifier(value: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_]+", value):
        raise MigrationError(f"unsafe SQL identifier: {value!r}")


def _single_create_table_statement(sql: str, table: str) -> bool:
    """Return True when recovery can safely reason about one CREATE TABLE only."""
    occurrences = len(CREATE_TABLE_RE.findall(sql))
    if occurrences != 1:
        return False
    stripped = CREATE_TABLE_RE.sub("", sql, count=1).strip()
    # The remaining statement is the column/key body plus the terminating semicolon.
    return stripped.startswith("(") and stripped.endswith(";")


def _temp_create_sql(sql: str, table: str) -> str:
    match = CREATE_TABLE_RE.search(sql)
    if not match or match.group("table") != table:
        raise MigrationError(f"cannot locate CREATE TABLE for {table}")
    return f"{sql[: match.start()]}CREATE TEMPORARY TABLE `{TEMP_VERIFY_TABLE}`{sql[match.end() :]}"


def _show_create(connection: pymysql.connections.Connection, table: str) -> str:
    _validate_identifier(table)
    with connection.cursor() as cursor:
        cursor.execute(f"SHOW CREATE TABLE `{table}`")
        row = cursor.fetchone()
    if not row or len(row) < 2:
        raise MigrationError(f"SHOW CREATE TABLE returned no definition for {table}")
    return str(row[1])


def _normalize_create(ddl: str, table: str) -> tuple[str, tuple[str, ...]]:
    """Return a table definition normalized for comparison.

    MySQL may report CHECK constraints in a different order for a temporary
    table than for the persisted table. Column and index order remain
    significant, so only CHECK clauses are extracted and sorted separately.
    """
    normalized = ddl.replace("\r\n", "\n").strip()
    normalized = re.sub(
        rf"^CREATE\s+(?:TEMPORARY\s+)?TABLE\s+`[^`]+`",
        f"CREATE TABLE `{table}`",
        normalized,
        count=1,
        flags=re.IGNORECASE,
    )
    normalized = re.sub(r"\s+AUTO_INCREMENT=\d+", "", normalized)

    check_lines: list[str] = []
    body_lines: list[str] = []
    for line in normalized.splitlines():
        stripped = line.strip()
        if stripped.startswith("CONSTRAINT ") and " CHECK (" in stripped:
            check_lines.append(stripped.rstrip(","))
        else:
            body_lines.append(line)
    body = re.sub(r"\s+", " ", "\n".join(body_lines)).strip()
    return body, tuple(sorted(check_lines))


def verify_table_structure(
    connection: pymysql.connections.Connection, migration: Migration
) -> str:
    table = extract_table_name(migration.sql)
    if table is None:
        raise MigrationError(
            f"migration {migration.version} has no CREATE TABLE statement; "
            "automatic recovery verification is not applicable"
        )
    if not _single_create_table_statement(migration.sql, table):
        raise MigrationError(
            f"migration {migration.version} is not a single CREATE TABLE statement; "
            "automatic recovery verification is not supported"
        )
    if not table_exists(connection, table):
        raise MigrationError(f"expected table {table} does not exist")

    with connection.cursor() as cursor:
        cursor.execute(f"DROP TEMPORARY TABLE IF EXISTS `{TEMP_VERIFY_TABLE}`")
    try:
        with connection.cursor() as cursor:
            cursor.execute(_temp_create_sql(migration.sql, table))
        expected = _normalize_create(_show_create(connection, TEMP_VERIFY_TABLE), table)
        actual = _normalize_create(_show_create(connection, table), table)
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f"DROP TEMPORARY TABLE IF EXISTS `{TEMP_VERIFY_TABLE}`")

    if expected != actual:
        raise MigrationError(
            f"structure mismatch for existing table {table} (migration "
            f"{migration.version}); refusing to register it as applied\n"
            f"expected: {expected[0]} checks={list(expected[1])}\n"
            f"actual:   {actual[0]} checks={list(actual[1])}"
        )
    return table


def record_migration(
    connection: pymysql.connections.Connection,
    migration: Migration,
    execution_ms: int,
) -> None:
    applied_at = datetime.now(timezone.utc).replace(tzinfo=None)
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO schema_migration "
            "(version, name, checksum, applied_at, execution_ms) "
            "VALUES (%s, %s, %s, %s, %s)",
            (migration.version, migration.name, migration.checksum, applied_at, execution_ms),
        )


def apply_migration(
    connection: pymysql.connections.Connection, migration: Migration
) -> str:
    table = extract_table_name(migration.sql)
    if table and table_exists(connection, table):
        verified_table = verify_table_structure(connection, migration)
        record_migration(connection, migration, execution_ms=0)
        return f"verified existing table {verified_table} and registered {migration.version}"

    started = time.perf_counter()
    with connection.cursor() as cursor:
        cursor.execute(migration.sql)
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    record_migration(connection, migration, execution_ms=elapsed_ms)
    return f"applied {migration.version}_{migration.name} ({elapsed_ms} ms)"


def acquire_lock(connection: pymysql.connections.Connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT GET_LOCK(%s, %s)", (LOCK_NAME, LOCK_TIMEOUT_SECONDS))
        result = cursor.fetchone()[0]
    if result != 1:
        raise MigrationError(
            f"could not acquire migration lock {LOCK_NAME!r} within "
            f"{LOCK_TIMEOUT_SECONDS}s; another migration may be running"
        )


def release_lock(connection: pymysql.connections.Connection) -> None:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT RELEASE_LOCK(%s)", (LOCK_NAME,))
            cursor.fetchone()
    except pymysql.MySQLError:
        # The connection may already be gone; MySQL releases session locks then.
        pass


def command_status(migrations: list[Migration], applied: dict[str, AppliedMigration]) -> None:
    pending = preflight(migrations, applied)
    print(f"database: {get_settings().mysql_database}")
    print(f"applied: {len(applied)}")
    for migration in migrations:
        state = "applied" if migration.version in applied else "pending"
        print(f"  {migration.version}_{migration.name}: {state} ({migration.checksum[:12]}...)")
    print(f"pending: {len(pending)}")


def command_dry_run(migrations: list[Migration], applied: dict[str, AppliedMigration]) -> None:
    pending = preflight(migrations, applied)
    print(f"-- dry-run: {len(applied)} applied, {len(pending)} pending; no writes performed")
    for migration in pending:
        print(f"\n-- {migration.version}_{migration.name} sha256={migration.checksum}")
        print(migration.sql.rstrip())
    if not pending:
        print("-- nothing to apply")


def command_verify(
    migrations: list[Migration],
    applied: dict[str, AppliedMigration],
    connection: pymysql.connections.Connection,
) -> None:
    pending = preflight(migrations, applied)
    if pending:
        raise MigrationError(
            f"cannot verify schema: {len(pending)} migration(s) are still pending"
        )
    checked = 0
    for migration in migrations:
        table = verify_table_structure(connection, migration)
        print(f"ok {migration.version} {table}")
        checked += 1
    print(f"verified {checked} applied migration(s); pending=0")


def command_migrate(migrations: list[Migration]) -> None:
    connection = connect()
    try:
        acquire_lock(connection)
        try:
            applied = load_applied(connection)
            pending = preflight(migrations, applied)
            if not pending:
                print("database is up to date; nothing to apply")
                return
            for migration in pending:
                print(apply_migration(connection, migration))
            final = load_applied(connection)
            if len(final) != len(migrations):
                raise MigrationError(
                    f"expected {len(migrations)} registered migrations, found {len(final)}"
                )
            print(f"migration complete: {len(final)} version(s) registered")
        finally:
            release_lock(connection)
    finally:
        connection.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Versioned MySQL migration runner")
    parser.add_argument(
        "--migrations-dir",
        type=Path,
        default=DEFAULT_MIGRATIONS_DIR,
        help="directory containing NNNN_name.sql files",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print pending SQL; no writes")
    mode.add_argument("--status", action="store_true", help="show applied/pending state")
    mode.add_argument("--verify", action="store_true", help="verify applied table structures")
    mode.add_argument(
        "--check",
        action="store_true",
        help="alias for --dry-run, suitable for deployment pre-checks",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        migrations = discover_migrations(args.migrations_dir)
        if args.verify or args.dry_run or args.check or args.status:
            connection = connect()
            try:
                applied = load_applied(connection)
                if args.verify:
                    command_verify(migrations, applied, connection)
                elif args.dry_run or args.check:
                    command_dry_run(migrations, applied)
                else:
                    command_status(migrations, applied)
            finally:
                connection.close()
            return 0
        command_migrate(migrations)
        return 0
    except (MigrationError, pymysql.MySQLError) as exc:
        print(f"migration failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
