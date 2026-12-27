from __future__ import annotations

import hashlib
import uuid

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError

from eval_platform.config import get_settings

pytestmark = pytest.mark.integration


def s3_client():
    """Return a client for the configured S3-compatible endpoint.

    The running P1.1 stack uses pgsty/silo, not official MinIO. The contract
    exercised here is the S3 object API only (put/get/list/delete), not a
    vendor-specific MinIO endpoint.
    """
    settings = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key_value,
        aws_secret_access_key=settings.s3_secret_key_value,
        region_name=settings.s3_region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


def test_s3_object_put_get_list_delete_roundtrip():
    settings = get_settings()
    client = s3_client()
    key = f"p1.2-contract-tests/{uuid.uuid4().hex}.bin"
    payload = b"rag-evaluation-platform P1.2 S3 contract test\n" + uuid.uuid4().bytes

    try:
        put = client.put_object(
            Bucket=settings.s3_bucket,
            Key=key,
            Body=payload,
            ContentType="application/octet-stream",
        )
        assert put["ResponseMetadata"]["HTTPStatusCode"] == 200

        fetched = client.get_object(Bucket=settings.s3_bucket, Key=key)["Body"].read()
        assert hashlib.sha256(fetched).hexdigest() == hashlib.sha256(payload).hexdigest()

        listed = client.list_objects_v2(
            Bucket=settings.s3_bucket, Prefix="p1.2-contract-tests/"
        )
        keys = {item["Key"] for item in listed.get("Contents", [])}
        assert key in keys
    finally:
        client.delete_object(Bucket=settings.s3_bucket, Key=key)

    with pytest.raises(ClientError) as error:
        client.head_object(Bucket=settings.s3_bucket, Key=key)
    assert error.value.response["Error"]["Code"] in {"404", "NoSuchKey", "NotFound"}
