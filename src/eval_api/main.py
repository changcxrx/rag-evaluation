import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from eval_api.health import router as health_router
from eval_auth.dependencies import get_current_identity, get_workbench_identity
from eval_auth.router import router as auth_router
from eval_dataset.router import router as datasets_router
from eval_report.router import router as reports_router
from eval_run.config_router import router as config_router
from eval_run.router import router as runs_router
from eval_run.scoring_router import router as scoring_router
from eval_target.router import router as targets_router
from eval_users.router import router as users_router
from eval_platform.config import Settings, get_settings
from eval_platform.logging import configure_logging, get_logger

APP_VERSION = "0.1.0"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging("eval-api", settings.log_level, settings.env)
    logger = get_logger("eval_api")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        logger.info(
            "api_started",
            extra={
                "environment": settings.env,
                "version": APP_VERSION,
                "port": settings.api_port,
            },
        )
        yield
        logger.info("api_stopped", extra={"version": APP_VERSION})

    app = FastAPI(
        title="RAG Evaluation Platform API",
        version=APP_VERSION,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.include_router(health_router)
    if settings.env == "development" and settings.workbench_key:
        app.dependency_overrides[get_current_identity] = get_workbench_identity
    else:
        app.include_router(auth_router)
        app.include_router(users_router)
    app.include_router(datasets_router)
    app.include_router(targets_router)
    app.include_router(reports_router)
    app.include_router(config_router)
    app.include_router(runs_router)
    app.include_router(scoring_router)

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", "")[:64] or uuid.uuid4().hex
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "request_failed",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                },
            )
            raise
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.info(
            "request_completed",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        response.headers["X-Request-ID"] = request_id
        return response

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    runtime_settings = get_settings()
    uvicorn.run(
        "eval_api.main:app",
        host=runtime_settings.api_host,
        port=runtime_settings.api_port,
        log_config=None,
        access_log=False,
    )
