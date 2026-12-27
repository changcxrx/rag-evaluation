from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from support import (
    EXPECTED_TABLES,
    ROOT,
    drop_all_tables,
    list_tables,
    query,
    run_script,
)

pytestmark = pytest.mark.integration


def migration_rows() -> list[tuple]:
    return query(
        "SELECT version, name, checksum, applied_at, execution_ms "
        "FROM schema_migration ORDER BY version"
    )


def test_clean_dry_run_does_not_create_tables():
    drop_all_tables()
    assert list_tables() == set()

    completed = run_script("migrate.py", "--dry-run")

    assert completed.returncode == 0, completed.stderr
    assert f"{len(EXPECTED_TABLES)} pending" in completed.stdout
    assert "CREATE TABLE" in completed.stdout
    assert list_tables() == set()
    assert "schema_migration" not in list_tables()


def test_apply_from_empty_database_and_repeat_is_idempotent():
    drop_all_tables()

    first = run_script("migrate.py")
    assert first.returncode == 0, first.stderr
    assert list_tables() == EXPECTED_TABLES
    assert len(migration_rows()) == len(EXPECTED_TABLES)

    second = run_script("migrate.py")
    assert second.returncode == 0, second.stderr
    assert "up to date" in second.stdout
    assert len(migration_rows()) == len(EXPECTED_TABLES)

    checksums = [row[2] for row in migration_rows()]
    assert len(set(checksums)) == len(checksums)
    assert all(re.fullmatch(r"[0-9a-f]{64}", checksum) for checksum in checksums)


def test_verify_reports_all_applied_tables():
    completed = run_script("migrate.py", "--verify")

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.count("ok ") == len(EXPECTED_TABLES)
    assert f"verified {len(EXPECTED_TABLES)} applied migration(s); pending=0" in completed.stdout


def test_checksum_mismatch_fails_without_writing(tmp_path: Path):
    before = migration_rows()
    copied = tmp_path / "migrations"
    shutil.copytree(ROOT / "migrations", copied)

    target = copied / "0018_eval_audit_log.sql"
    target.write_text(target.read_text(encoding="utf-8") + "\n-- changed\n", encoding="utf-8")

    completed = run_script("migrate.py", migrations_dir=copied)

    assert completed.returncode == 1
    assert "checksum mismatch" in completed.stderr
    assert migration_rows() == before


def test_dry_run_also_rejects_checksum_mismatch(tmp_path: Path):
    copied = tmp_path / "migrations"
    shutil.copytree(ROOT / "migrations", copied)
    target = copied / "0000_schema_migration.sql"
    target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    completed = run_script("migrate.py", "--dry-run", migrations_dir=copied)

    assert completed.returncode == 1
    assert "checksum mismatch" in completed.stderr


def test_interrupted_create_table_is_verified_then_registered():
    query("DELETE FROM schema_migration WHERE version = '0018'")

    completed = run_script("migrate.py")

    assert completed.returncode == 0, completed.stderr
    assert "verified existing table eval_audit_log" in completed.stdout
    assert len(migration_rows()) == len(EXPECTED_TABLES)


def test_existing_table_with_wrong_structure_fails_then_recovers():
    query("DELETE FROM schema_migration WHERE version = '0018'")
    query("ALTER TABLE eval_audit_log ADD COLUMN unexpected_column INT NULL")

    failed = run_script("migrate.py")

    assert failed.returncode == 1
    assert "structure mismatch" in failed.stderr
    assert query("SELECT COUNT(*) FROM schema_migration WHERE version = '0018'")[0][0] == 0

    query("DROP TABLE eval_audit_log")
    recovered = run_script("migrate.py")

    assert recovered.returncode == 0, recovered.stderr
    assert query("SELECT COUNT(*) FROM schema_migration WHERE version = '0018'")[0][0] == 1
    assert "unexpected_column" not in {
        row[0]
        for row in query(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND table_name = 'eval_audit_log'"
        )
    }
