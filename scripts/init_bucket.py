import time

from botocore.exceptions import ClientError

from eval_platform.config import get_settings
from eval_platform.logging import configure_logging, get_logger
from eval_storage.connections import build_s3_client

logger = get_logger("eval_init")
_MISSING_BUCKET_CODES = {"404", "NoSuchBucket", "NotFound"}


def ensure_bucket(client, bucket: str) -> bool:
    try:
        client.head_bucket(Bucket=bucket)
        return False
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code not in _MISSING_BUCKET_CODES:
            raise
        client.create_bucket(Bucket=bucket)
        return True


def main() -> int:
    settings = get_settings()
    configure_logging("eval-init", settings.log_level, settings.env)
    client = build_s3_client(settings)
    try:
        for attempt in range(1, 16):
            try:
                created = ensure_bucket(client, settings.s3_bucket)
                logger.info(
                    "bucket_ready",
                    extra={
                        "bucket": settings.s3_bucket,
                        "bucket_created": created,
                        "attempt": attempt,
                    },
                )
                return 0
            except Exception as exc:
                if attempt == 15:
                    logger.exception(
                        "bucket_init_failed",
                        extra={
                            "bucket": settings.s3_bucket,
                            "error_type": type(exc).__name__,
                        },
                    )
                    return 1
                logger.warning(
                    "bucket_init_retry",
                    extra={"attempt": attempt, "error_type": type(exc).__name__},
                )
                time.sleep(2)
    finally:
        client.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
