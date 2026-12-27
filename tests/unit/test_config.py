import pytest
from pydantic import ValidationError

from eval_platform.config import Settings, get_settings


def test_settings_loads_from_environment(monkeypatch):
    monkeypatch.setenv("EVAL_MYSQL_DATABASE", "rag_eval_test")
    monkeypatch.setenv("EVAL_S3_BUCKET", "test-bucket")
    monkeypatch.setenv("EVAL_LOG_LEVEL", "debug")
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.mysql_database == "rag_eval_test"
    assert settings.s3_bucket == "test-bucket"
    assert settings.log_level == "DEBUG"
    assert settings.mysql_password_value


def test_missing_mysql_password_fails(monkeypatch):
    monkeypatch.delenv("EVAL_MYSQL_PASSWORD")
    get_settings.cache_clear()

    with pytest.raises(ValidationError):
        Settings()


def test_missing_s3_secret_fails(monkeypatch):
    monkeypatch.delenv("EVAL_S3_SECRET_KEY")
    get_settings.cache_clear()

    with pytest.raises(ValidationError):
        Settings()


def test_missing_jwt_secret_fails(monkeypatch):
    monkeypatch.delenv("EVAL_JWT_SECRET")
    get_settings.cache_clear()

    with pytest.raises(ValidationError):
        Settings()


def test_short_jwt_secret_fails(monkeypatch):
    monkeypatch.setenv("EVAL_JWT_SECRET", "too-short")
    get_settings.cache_clear()

    with pytest.raises(ValidationError):
        Settings()


def test_invalid_log_level_fails(monkeypatch):
    monkeypatch.setenv("EVAL_LOG_LEVEL", "LOUD")
    get_settings.cache_clear()

    with pytest.raises(ValidationError):
        Settings()


def test_secrets_are_not_exposed_in_repr():
    settings = get_settings()
    representation = repr(settings)

    assert settings.mysql_password_value not in representation
    assert settings.redis_password_value not in representation
    assert settings.s3_secret_key_value not in representation
