from __future__ import annotations

import re

import pytest

from support import query, run_script

pytestmark = pytest.mark.integration


def test_seed_creates_one_default_workspace_and_is_idempotent():
    query("DELETE FROM workspace")

    first = run_script("seed.py")
    assert first.returncode == 0, first.stderr
    assert "workspace created" in first.stdout

    second = run_script("seed.py")
    assert second.returncode == 0, second.stderr
    assert "workspace already present" in second.stdout

    rows = query("SELECT id, name, slug, status FROM workspace")
    assert len(rows) == 1
    workspace_id, name, slug, status = rows[0]
    assert re.fullmatch(r"[0-9a-f]{32}", workspace_id)
    assert name == "Default Workspace"
    assert slug == "default"
    assert status == 1

    users = query("SELECT COUNT(*) FROM platform_user")[0][0]
    assert users == 0, "seed must not fabricate users or passwords"


def test_seed_dry_run_does_not_write():
    query("DELETE FROM workspace")

    completed = run_script("seed.py", "--dry-run")

    assert completed.returncode == 0, completed.stderr
    assert "dry-run: would create workspace" in completed.stdout
    assert query("SELECT COUNT(*) FROM workspace")[0][0] == 0
