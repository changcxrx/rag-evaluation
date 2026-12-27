from __future__ import annotations

import pytest

from support import EXPECTED_TABLES, list_tables, query

pytestmark = pytest.mark.integration

WORKSPACE_TABLES = {
    "platform_user",
    "platform_api_key",
    "eval_target",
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

EXPECTED_INDEXES = {
    "workspace": {
        "uk_workspace_slug": ("slug",),
    },
    "platform_user": {
        "uk_user_email": ("workspace_id", "email"),
        "idx_user_role": ("workspace_id", "role"),
    },
    "platform_api_key": {
        "uk_api_key_hash": ("key_hash",),
        "idx_api_key_workspace": ("workspace_id", "enabled"),
    },
    "platform_refresh_token": {
        "uk_refresh_hash": ("token_hash",),
        "idx_refresh_user": ("user_id", "revoked_at"),
    },
    "eval_target": {
        "uk_target_name": ("workspace_id", "name"),
        "idx_target_enabled": ("workspace_id", "enabled"),
        "idx_target_health": ("health_status",),
    },
    "eval_target_credential": {
        "uk_target_cred": ("target_id", "credential_type"),
    },
    "eval_target_snapshot": {
        "uk_snapshot_run": ("run_id",),
        "idx_snapshot_target": ("target_id", "captured_at"),
    },
    "eval_dataset": {
        "uk_dataset_name": ("workspace_id", "active_key"),
        "idx_dataset_status": ("workspace_id", "status"),
    },
    "eval_dataset_version": {
        "uk_version_no": ("dataset_id", "version_no"),
        "idx_version_hash": ("dataset_id", "file_hash"),
        "idx_version_legacy": ("legacy_version_id",),
    },
    "eval_dataset_sample": {
        "uk_sample_seq": ("version_id", "seq"),
        "uk_sample_id": ("version_id", "sample_id"),
        "idx_sample_dataset": ("dataset_id",),
    },
    "eval_dataset_import_log": {
        "idx_import_dataset": ("dataset_id", "status"),
        "idx_import_hash": ("file_hash",),
    },
    "eval_run": {
        "uk_run_legacy": ("legacy_run_id",),
        "idx_run_workspace": ("workspace_id", "created_at"),
        "idx_run_target": ("target_id", "status"),
        "idx_run_status": ("status",),
    },
    "eval_run_batch": {
        "uk_batch_no": ("run_id", "batch_no"),
        "idx_batch_status": ("run_id", "status"),
    },
    "eval_case_result": {
        "uk_case": ("run_id", "case_id"),
        "idx_case_status": ("run_id", "case_status"),
        "idx_case_exec_hash": ("execution_hash",),
    },
    "eval_metric_result": {
        "uk_metric": ("case_result_id", "metric_name"),
        "idx_metric_run": ("run_id", "metric_name"),
    },
    "eval_judge_model": {
        "uk_judge_name": ("workspace_id", "name"),
    },
    "eval_worker_credential": {
        "uk_worker_hash": ("token_hash",),
        "idx_worker_enabled": ("enabled", "name"),
    },
    "eval_audit_log": {
        "idx_audit_ws": ("workspace_id", "created_at"),
        "idx_audit_action": ("action", "created_at"),
        "idx_audit_target": ("target_id", "created_at"),
    },
    "eval_report": {
        "idx_report_run": ("workspace_id", "run_id", "report_type", "report_version"),
        "idx_report_comparison": ("workspace_id", "comparison_id"),
    },
    "eval_run_comparison": {
        "idx_comparison_workspace": ("workspace_id", "created_at"),
        "idx_comparison_baseline": ("baseline_run_id",),
        "idx_comparison_candidate": ("candidate_run_id",),
        "idx_comparison_report": ("report_id",),
    },
}

EXPECTED_JSON_CHECKS = {
    "eval_target": {"capabilities_json"},
    "eval_target_snapshot": {
        "capabilities_json",
        "model_json",
        "generation_json",
        "retrieval_json",
        "kbs_json",
        "metric_rule_versions",
        "judge_snapshot",
        "unavailable_fields",
    },
    "eval_dataset_sample": {"context", "additional_metadata", "raw_json"},
    "eval_run": {
        "judge_model_snapshot",
        "metric_names",
        "metric_rule_versions",
        "case_ids",
    },
    "eval_run_batch": {"case_ids"},
    "eval_case_result": {"golden_context", "retrieval_context", "evidence_chunks"},
    "eval_judge_model": {"params"},
    "eval_report": {"summary", "report_content"},
    "eval_run_comparison": {"compatibility", "summary"},
}


def test_exact_table_set_and_absent_legacy_tables():
    tables = list_tables()
    assert tables == EXPECTED_TABLES
    assert "eval_legacy_map" not in tables
    assert "migration_checkpoint" not in tables


def test_all_tables_are_innodb_utf8mb4():
    rows = query(
        "SELECT table_name, engine, table_collation "
        "FROM information_schema.tables WHERE table_schema = DATABASE()"
    )
    assert len(rows) == len(EXPECTED_TABLES)
    for table_name, engine, collation in rows:
        assert engine == "InnoDB", table_name
        assert collation == "utf8mb4_0900_ai_ci", table_name


def test_primary_keys_follow_uuid_contract_with_documented_exceptions():
    rows = query(
        "SELECT table_name, column_name, column_type, extra "
        "FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND column_key = 'PRI' "
        "ORDER BY table_name, ordinal_position"
    )
    assert len(rows) == len(EXPECTED_TABLES)
    for table_name, column_name, column_type, extra in rows:
        if table_name == "schema_migration":
            assert column_name == "version"
            assert column_type == "varchar(32)"
        elif table_name == "eval_audit_log":
            assert column_name == "id"
            assert column_type == "bigint"
            assert "auto_increment" in extra
        else:
            assert column_name == "id", table_name
            assert column_type == "char(32)", table_name


def test_workspace_isolation_columns():
    rows = query(
        "SELECT table_name FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND column_name = 'workspace_id'"
    )
    assert {row[0] for row in rows} == WORKSPACE_TABLES


def test_dataset_active_key_is_stored_generated_column():
    rows = query(
        "SELECT generation_expression, extra FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND table_name = 'eval_dataset' "
        "AND column_name = 'active_key'"
    )
    assert len(rows) == 1
    expression, extra = rows[0]
    assert "deleted_at" in expression
    assert "name" in expression
    assert "STORED GENERATED" in extra


def test_expected_indexes_and_column_order():
    rows = query(
        "SELECT table_name, index_name, seq_in_index, column_name "
        "FROM information_schema.statistics "
        "WHERE table_schema = DATABASE() AND index_name <> 'PRIMARY' "
        "ORDER BY table_name, index_name, seq_in_index"
    )
    actual: dict[str, dict[str, list[str]]] = {}
    for table_name, index_name, _seq, column_name in rows:
        actual.setdefault(table_name, {}).setdefault(index_name, []).append(column_name)

    for table_name, expected_indexes in EXPECTED_INDEXES.items():
        assert set(actual.get(table_name, {})) == set(expected_indexes), table_name
        for index_name, expected_columns in expected_indexes.items():
            assert tuple(actual[table_name][index_name]) == expected_columns, (
                table_name,
                index_name,
            )


def test_json_fields_have_named_json_valid_checks():
    rows = query(
        "SELECT tc.table_name, cc.constraint_name, cc.check_clause "
        "FROM information_schema.table_constraints tc "
        "JOIN information_schema.check_constraints cc "
        "  ON cc.constraint_schema = tc.constraint_schema "
        " AND cc.constraint_name = tc.constraint_name "
        "WHERE tc.constraint_schema = DATABASE() AND tc.constraint_type = 'CHECK'"
    )
    actual: dict[str, dict[str, str]] = {}
    for table_name, constraint_name, clause in rows:
        assert "json_valid" in clause.lower(), (table_name, constraint_name)
        actual.setdefault(table_name, {})[constraint_name] = clause

    assert set(actual) == set(EXPECTED_JSON_CHECKS)
    for table_name, fields in EXPECTED_JSON_CHECKS.items():
        clauses = actual[table_name]
        assert len(clauses) == len(fields), table_name
        for field in fields:
            matching = [name for name in clauses if field in name]
            assert matching, (table_name, field)
            assert any(field in clauses[name] for name in matching), (table_name, field)


def test_no_database_foreign_keys():
    rows = query(
        "SELECT COUNT(*) FROM information_schema.referential_constraints "
        "WHERE constraint_schema = DATABASE()"
    )
    assert rows[0][0] == 0


def test_status_and_run_defaults():
    expected = {
        ("eval_target", "health_status"): "unknown",
        ("eval_target", "timeout_ms"): "60000",
        ("eval_run", "status"): "pending",
        ("eval_run", "batch_size"): "5",
        ("eval_run", "rerunnable"): "1",
        ("eval_case_result", "execution_status"): "pending",
        ("eval_case_result", "case_status"): "pending",
        ("eval_metric_result", "status"): "completed",
        ("schema_migration", "execution_ms"): "0",
    }
    for (table_name, column_name), default in expected.items():
        rows = query(
            "SELECT column_default FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND table_name = %s AND column_name = %s",
            (table_name, column_name),
        )
        assert rows and str(rows[0][0]) == default, (table_name, column_name, rows)
