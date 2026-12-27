import boto3
from botocore.config import Config
from peewee import MySQLDatabase

from eval_platform.config import Settings
from eval_storage.redis import build_redis_client

__all__ = ["build_mysql_database", "build_redis_client", "build_s3_client"]


def build_mysql_database(settings: Settings) -> MySQLDatabase:
    return MySQLDatabase(
        settings.mysql_database,
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password_value,
        charset="utf8mb4",
        connect_timeout=settings.mysql_connect_timeout,
        read_timeout=settings.mysql_connect_timeout,
        write_timeout=settings.mysql_connect_timeout,
    )


def build_s3_client(settings: Settings):
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key_value,
        aws_secret_access_key=settings.s3_secret_key_value,
        region_name=settings.s3_region,
        config=Config(
            connect_timeout=2,
            read_timeout=2,
            retries={"max_attempts": 0},
            s3={"addressing_style": "path"},
        ),
    )
