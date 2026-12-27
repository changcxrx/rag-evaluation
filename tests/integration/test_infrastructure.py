import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from eval_api.health import _check_mysql, _check_redis, _check_s3
from eval_api.main import create_app
from eval_platform.config import get_settings
from eval_worker.main import check_redis

pytestmark = pytest.mark.integration


def test_mysql_connection():
    _check_mysql(get_settings())


def test_redis_connection():
    _check_redis(get_settings())


def test_s3_bucket_connection():
    _check_s3(get_settings())


def test_healthz_with_real_dependencies():
    with TestClient(create_app()) as client:
        response = client.get("/healthz")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["dependencies"] == {
        "mysql": "ok",
        "redis": "ok",
        "s3": "ok",
    }


def test_worker_check_entrypoint():
    completed = subprocess.run(
        [sys.executable, "-m", "eval_worker.main", "--check"],
        capture_output=True,
        text=True,
        timeout=30,
        env=os.environ.copy(),
    )

    assert completed.returncode == 0, completed.stderr
    assert "worker_redis_ok" in completed.stdout


def test_worker_redis_check():
    check_redis(get_settings())
