"""EvalRun management and execution HTTP endpoints."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request

from eval_auth.dependencies import require_permission
from eval_auth.identity import Identity
from eval_auth.permissions import Permission, WorkspaceAccessDenied
from eval_platform.config import get_settings

from .errors import RunError
from .executor import RunExecutor
from .schemas import (
    BatchListResponse,
    BatchResponse,
    CaseDetailResponse,
    CaseExecutionResponse,
    CaseListResponse,
    CaseResponse,
    RunCreateRequest,
    RunDetailResponse,
    RunListResponse,
    RunProgressResponse,
    RunResponse,
    SnapshotResponse,
)
from .scoring_schemas import (
    CaseMetricResponse,
    MetricCaseListResponse,
    MetricResultListResponse,
    MetricSummaryResponse,
    ScoringStatusResponse,
)
from .scoring_service import ScoringService
from .service import RunService

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])
RUN_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")


def get_run_service() -> RunService:
    return RunService(get_settings())


def get_scoring_service() -> ScoringService:
    return ScoringService(get_settings())


def _http_error(exc: RunError | WorkspaceAccessDenied) -> HTTPException:
    detail = {"code": getattr(exc, "code", "run_error"), "message": str(exc)}
    return HTTPException(status_code=getattr(exc, "status_code", 400), detail=detail)


def _detail(run, snapshot, batches) -> RunDetailResponse:
    base = RunResponse.from_record(run)
    return RunDetailResponse(
        **base.model_dump(),
        snapshot=SnapshotResponse.from_record(snapshot) if snapshot else None,
        batches=[BatchResponse.from_record(batch) for batch in batches],
    )


@router.post("", response_model=RunDetailResponse, status_code=201)
def create_run(
    payload: RunCreateRequest,
    background: BackgroundTasks,
    request: Request,
    identity: Identity = Depends(require_permission(Permission.CREATE)),
    service: RunService = Depends(get_run_service),
) -> RunDetailResponse:
    try:
        run, _ = service.create_run(
            identity, payload,
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
        )
        run, snapshot, batches, _ = service.get_run(identity, run.run_id)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    if payload.dispatch:
        background.add_task(RunExecutor(get_settings(), service).execute_run,
                            run.run_id, identity.workspace_id)
    return _detail(run, snapshot, batches)


@router.get("", response_model=RunListResponse)
def list_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None, max_length=24),
    dataset_id: str | None = Query(default=None, min_length=32, max_length=32),
    target_id: str | None = Query(default=None, min_length=32, max_length=32),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: RunService = Depends(get_run_service),
) -> RunListResponse:
    result = service.list_runs(identity, page, page_size, status, dataset_id, target_id)
    running = service.running_counts([item.run_id for item in result.items])
    return RunListResponse(
        items=[RunResponse.from_record(item, running.get(item.run_id, 0))
               for item in result.items],
        page=result.page, page_size=result.page_size, total=result.total,
        pages=result.pages,
    )


@router.get("/{run_id}", response_model=RunDetailResponse)
def get_run(
    run_id: str = RUN_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: RunService = Depends(get_run_service),
) -> RunDetailResponse:
    try:
        run, snapshot, batches, _ = service.get_run(identity, run_id)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return _detail(run, snapshot, batches)


@router.get("/{run_id}/progress", response_model=RunProgressResponse)
def get_progress(
    run_id: str = RUN_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: RunService = Depends(get_run_service),
) -> RunProgressResponse:
    try:
        progress = service.get_progress(identity, run_id)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return RunProgressResponse.from_record(run_id, progress)


@router.get("/{run_id}/batches", response_model=BatchListResponse)
def list_batches(
    run_id: str = RUN_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: RunService = Depends(get_run_service),
) -> BatchListResponse:
    try:
        batches = service.list_batches(identity, run_id)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return BatchListResponse(
        items=[BatchResponse.from_record(batch) for batch in batches],
        total=len(batches),
    )


@router.get("/{run_id}/cases", response_model=CaseListResponse)
def list_cases(
    run_id: str = RUN_ID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None, max_length=24),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: RunService = Depends(get_run_service),
) -> CaseListResponse:
    try:
        result = service.list_cases(identity, run_id, page, page_size, status)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return CaseListResponse(
        items=[CaseResponse.from_record(case) for case in result.items],
        page=result.page, page_size=result.page_size, total=result.total,
        pages=result.pages,
    )


@router.get("/{run_id}/cases/{case_id}", response_model=CaseDetailResponse)
def get_case(
    run_id: str = RUN_ID,
    case_id: str = Path(..., min_length=1, max_length=255),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: RunService = Depends(get_run_service),
) -> CaseDetailResponse:
    try:
        case = service.get_case(identity, run_id, case_id)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return CaseDetailResponse.from_record(case)


@router.get("/{run_id}/cases/{case_id}/execution", response_model=CaseExecutionResponse)
def get_case_execution(
    run_id: str = RUN_ID,
    case_id: str = Path(..., min_length=1, max_length=255),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: RunService = Depends(get_run_service),
) -> CaseExecutionResponse:
    try:
        case = service.get_case(identity, run_id, case_id)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return CaseExecutionResponse.from_record(case)


@router.get("/{run_id}/scoring", response_model=ScoringStatusResponse)
def get_scoring_status(
    run_id: str = RUN_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ScoringService = Depends(get_scoring_service),
) -> ScoringStatusResponse:
    try:
        return ScoringStatusResponse(**service.status(run_id, identity.workspace_id))
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc


@router.get("/{run_id}/metrics/summary", response_model=MetricSummaryResponse)
def get_metric_summary(
    run_id: str = RUN_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ScoringService = Depends(get_scoring_service),
) -> MetricSummaryResponse:
    try:
        return MetricSummaryResponse(**service.summary(run_id, identity.workspace_id))
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc


@router.get("/{run_id}/metrics", response_model=MetricResultListResponse)
def list_metric_results(
    run_id: str = RUN_ID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    metric_name: str | None = Query(default=None, max_length=64),
    status: str | None = Query(default=None, max_length=32),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ScoringService = Depends(get_scoring_service),
) -> MetricResultListResponse:
    try:
        result = service.results(run_id, identity.workspace_id, page, page_size,
                                 metric_name, status)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return MetricResultListResponse(**result)


@router.get("/{run_id}/cases/{case_id}/metrics", response_model=CaseMetricResponse)
def get_case_metrics(
    run_id: str = RUN_ID,
    case_id: str = Path(..., min_length=1, max_length=255),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ScoringService = Depends(get_scoring_service),
) -> CaseMetricResponse:
    try:
        return CaseMetricResponse(**service.case_metrics(run_id, identity.workspace_id,
                                                        case_id))
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc


@router.get("/{run_id}/metrics/{metric_name}/cases", response_model=MetricCaseListResponse)
def list_metric_cases(
    run_id: str = RUN_ID,
    metric_name: str = Path(..., min_length=1, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ScoringService = Depends(get_scoring_service),
) -> MetricCaseListResponse:
    try:
        result = service.metric_cases(run_id, identity.workspace_id, metric_name,
                                      page, page_size)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return MetricCaseListResponse(**result)


@router.post("/{run_id}/cancel", response_model=RunDetailResponse)
def cancel_run(
    request: Request,
    run_id: str = RUN_ID,
    identity: Identity = Depends(require_permission(Permission.UPDATE)),
    service: RunService = Depends(get_run_service),
) -> RunDetailResponse:
    try:
        service.cancel_run(
            identity, run_id,
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
        )
        run, snapshot, batches, _ = service.get_run(identity, run_id)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return _detail(run, snapshot, batches)


@router.post("/{run_id}/dispatch", response_model=RunDetailResponse)
def dispatch_run(
    request: Request,
    background: BackgroundTasks,
    run_id: str = RUN_ID,
    identity: Identity = Depends(require_permission(Permission.CREATE)),
    service: RunService = Depends(get_run_service),
) -> RunDetailResponse:
    try:
        service.dispatch_run(
            identity, run_id,
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
        )
        run, snapshot, batches, _ = service.get_run(identity, run_id)
    except (RunError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    background.add_task(RunExecutor(get_settings(), service).execute_run,
                        run.run_id, identity.workspace_id)
    return _detail(run, snapshot, batches)
