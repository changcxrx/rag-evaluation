import os

import pytest

from eval_platform.config import get_settings

_TEST_ENV = {
    "EVAL_ENV": "test",
    "EVAL_LOG_LEVEL": "INFO",
    "EVAL_API_PORT": "9385",
    "EVAL_MYSQL_HOST": "mysql",
    "EVAL_MYSQL_PORT": "3306",
    "EVAL_MYSQL_DATABASE": "rag_eval",
    "EVAL_MYSQL_USER": "rag_eval",
    "EVAL_MYSQL_PASSWORD": "test-mysql-password",
    "EVAL_JWT_SECRET": "test-only-jwt-secret-0123456789abcdef",
    "EVAL_JWT_ACCESS_TTL": "900",
    "EVAL_JWT_REFRESH_TTL": "604800",
    "EVAL_REDIS_HOST": "redis",
    "EVAL_REDIS_PORT": "6379",
    "EVAL_REDIS_PASSWORD": "test-redis-password",
    "EVAL_S3_ENDPOINT": "http://minio:9000",
    "EVAL_S3_BUCKET": "rag-eval-datasets",
    "EVAL_S3_ACCESS_KEY": "rag_eval",
    "EVAL_S3_SECRET_KEY": "test-s3-secret",
    "EVAL_DATASET_STORAGE_PREFIX": "p1.3.3-tests",
    "EVAL_MASTER_KEY": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
    "EVAL_WORKER_NAME": "eval-worker-test",
    "EVAL_WORKER_HEARTBEAT_SECONDS": "5",
}

for key, value in _TEST_ENV.items():
    os.environ.setdefault(key, value)

# TestClient uses an HTTP base URL; Secure cookies are intentionally not sent
# over that transport. Production keeps EVAL_AUTH_COOKIE_SECURE=true and is
# verified separately through the browser.
os.environ["EVAL_AUTH_COOKIE_SECURE"] = "false"
# Keep integration-test objects inside a dedicated prefix; API defaults to
# "datasets" and production .env is not changed by the test suite.
os.environ["EVAL_DATASET_STORAGE_PREFIX"] = "p1.3.3-tests"


@pytest.fixture(autouse=True)
def clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
