from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the evaluation platform.

    Secrets have no defaults on purpose: a missing value must fail startup instead
    of silently falling back to a fabricated credential.
    """

    model_config = SettingsConfigDict(
        env_prefix="EVAL_",
        env_file=None,
        extra="ignore",
        case_sensitive=False,
    )

    env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    api_host: str = "0.0.0.0"
    api_port: int = Field(default=9385, ge=1, le=65535)

    jwt_secret: SecretStr
    jwt_access_ttl: int = Field(default=900, ge=1, le=86400)
    jwt_refresh_ttl: int = Field(default=604800, ge=60, le=2592000)
    auth_cookie_secure: bool = False
    # Only the local web proxy and API share this key. Empty keeps bearer auth.
    workbench_key: SecretStr | None = None

    @field_validator("workbench_key", mode="before")
    @classmethod
    def validate_workbench_key(cls, value):
        if value is None or value == "":
            return None
        raw = value.get_secret_value() if isinstance(value, SecretStr) else str(value)
        if len(raw) != 64 or any(c not in "0123456789abcdef" for c in raw):
            raise ValueError("EVAL_WORKBENCH_KEY must contain 64 lowercase hex characters")
        return value

    mysql_host: str = "mysql"
    mysql_port: int = Field(default=3306, ge=1, le=65535)
    mysql_database: str = "rag_eval"
    mysql_user: str = "rag_eval"
    mysql_password: SecretStr
    mysql_connect_timeout: int = Field(default=3, ge=1, le=30)

    redis_host: str = "redis"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_db: int = Field(default=0, ge=0, le=15)
    redis_password: SecretStr
    redis_socket_timeout: float = Field(default=2.0, gt=0, le=30)

    s3_endpoint: str = "http://minio:9000"
    s3_bucket: str
    s3_access_key: SecretStr
    s3_secret_key: SecretStr
    s3_region: str = "us-east-1"
    dataset_storage_prefix: str = "datasets"

    # AES-256-GCM key (base64, 32 bytes) for Target credentials. Optional at
    # startup so deployments without Target credentials still boot; credential
    # endpoints return a configuration error until it is set.
    master_key: SecretStr | None = None
    target_default_timeout_ms: int = Field(default=60000, ge=1000, le=120000)

    worker_name: str = "eval-worker-1"
    worker_heartbeat_seconds: int = Field(default=30, ge=5, le=300)
    worker_api_base_url: str = "http://eval-api:9385"
    worker_token: SecretStr | None = None
    eval_queue_stream: str = "rag_eval_queue"
    eval_queue_group: str = "rag_eval_workers"
    eval_dead_letter_stream: str = "rag_eval_dead_letter"
    eval_scoring_batch_size: int = Field(default=5, ge=1, le=50)

    @property
    def worker_token_value(self) -> str | None:
        return None if self.worker_token is None else self.worker_token.get_secret_value()

    @field_validator("jwt_secret", mode="before")
    @classmethod
    def validate_jwt_secret(cls, value: object) -> object:
        raw = value.get_secret_value() if isinstance(value, SecretStr) else str(value)
        if len(raw.encode("utf-8")) < 32:
            raise ValueError("EVAL_JWT_SECRET must be at least 32 bytes")
        return value

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        level = value.upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if level not in allowed:
            raise ValueError(f"EVAL_LOG_LEVEL must be one of {sorted(allowed)}")
        return level

    @field_validator("mysql_database", "mysql_user", "s3_bucket", "dataset_storage_prefix")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value

    @property
    def jwt_secret_value(self) -> str:
        return self.jwt_secret.get_secret_value()

    @property
    def mysql_password_value(self) -> str:
        return self.mysql_password.get_secret_value()

    @property
    def redis_password_value(self) -> str:
        return self.redis_password.get_secret_value()

    @property
    def s3_access_key_value(self) -> str:
        return self.s3_access_key.get_secret_value()

    @property
    def s3_secret_key_value(self) -> str:
        return self.s3_secret_key.get_secret_value()

    @property
    def master_key_value(self) -> str | None:
        if self.master_key is None:
            return None
        return self.master_key.get_secret_value()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
