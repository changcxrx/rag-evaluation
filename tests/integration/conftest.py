from __future__ import annotations

import pytest

from support import require_test_database, run_script, schema_is_current


@pytest.fixture(scope="session", autouse=True)
def _guard_database():
    require_test_database()
    yield


@pytest.fixture(autouse=True)
def ensure_schema():
    settings = require_test_database()
    if schema_is_current(settings):
        return
    completed = run_script("migrate.py")
    if completed.returncode != 0:
        pytest.fail(
            "failed to prepare the test schema:\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
