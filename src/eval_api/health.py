import asyncio
from collections.abc import Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from eval_platform.config import Settings
from eval_platform.logging import get_logger
from eval_storage.connections import (
    build_mysql_database,
    build_redis_client,
    build_s3_client,
)

router = APIRouter()
logger = get_logger("eval_api.health")


def _check_mysql(settings: Settings) -> None:
    database = build_mysql_database(settings)
    with database.connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            row = cursor.fetchone()
    if not row or int(row[0]) != 1:
        raise RuntimeError("MySQL SELECT 1 returned an unexpected result")



def _check_redis(settings: Settings) -> None:
    client = build_redis_client(settings)
    try:
        if client.ping() is not True:
            raise RuntimeError("Redis PING did not return PONG")
    finally:
        client.close()


def _check_s3(settings: Settings) -> None:
    client = build_s3_client(settings)
    try:
        client.head_bucket(Bucket=settings.s3_bucket)
    finally:
        client.close()


_CHECKS: tuple[tuple[str, Callable[[Settings], None]], ...] = (
    ("mysql", _check_mysql),
    ("redis", _check_redis),
    ("s3", _check_s3),
)


async def _run_checks(settings: Settings) -> tuple[dict[str, str], dict[str, str]]:
    results = await asyncio.gather(
        *(asyncio.to_thread(check, settings) for _, check in _CHECKS),
        return_exceptions=True,
    )
    dependencies: dict[str, str] = {}
    errors: dict[str, str] = {}
    for (name, _), result in zip(_CHECKS, results, strict=True):
        if isinstance(result, BaseException):
            dependencies[name] = "error"
            errors[name] = type(result).__name__
            logger.warning(
                "dependency_check_failed",
                extra={"dependency": name, "error_type": type(result).__name__},
            )
        else:
            dependencies[name] = "ok"
    return dependencies, errors


async def _health_response(settings: Settings) -> JSONResponse:
    dependencies, errors = await _run_checks(settings)
    healthy = all(value == "ok" for value in dependencies.values())
    payload: dict[str, object] = {
        "status": "ok" if healthy else "error",
        "dependencies": dependencies,
    }
    if errors:
        payload["errors"] = errors
    return JSONResponse(payload, status_code=200 if healthy else 503)


@router.get("/healthz")
async def healthz(request: Request) -> JSONResponse:
    return await _health_response(request.app.state.settings)


@router.get("/api/healthz", include_in_schema=False)
async def healthz_alias(request: Request) -> JSONResponse:
    return await _health_response(request.app.state.settings)
