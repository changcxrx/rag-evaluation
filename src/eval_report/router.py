"""Authenticated report, analysis, comparison and export endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response

from eval_auth.dependencies import require_permission
from eval_auth.identity import Identity
from eval_auth.permissions import Permission, WorkspaceAccessDenied
from eval_platform.config import get_settings

from .errors import ReportError
from .export import to_html
from .schemas import ComparisonCreateRequest
from .service import ReportService

router = APIRouter(prefix="/api/v1", tags=["reports"])
RUN_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
REPORT_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
COMPARISON_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")


def get_report_service() -> ReportService:
    return ReportService(get_settings())


def _error(exc: ReportError | WorkspaceAccessDenied) -> HTTPException:
    detail = {"code": getattr(exc, "code", "report_error"), "message": str(exc)}
    return HTTPException(status_code=getattr(exc, "status_code", 400), detail=detail)


@router.post("/runs/compare", status_code=201)
def create_comparison(
    payload: ComparisonCreateRequest,
    identity: Identity = Depends(require_permission(Permission.CREATE)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    try:
        return service.create_comparison(identity, payload)
    except ReportError as exc:
        raise _error(exc) from exc


@router.post("/runs/{run_id}/report", status_code=201)
def generate_run_report(
    run_id: str = RUN_ID,
    identity: Identity = Depends(require_permission(Permission.CREATE)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    try:
        return service.generate_run_report(identity, run_id)
    except ReportError as exc:
        raise _error(exc) from exc


@router.get("/runs/{run_id}/report")
def get_latest_run_report(
    run_id: str = RUN_ID,
    include_cases: bool = Query(default=True),
    metric_name: str | None = Query(default=None, max_length=64),
    min_score: float | None = Query(default=None, ge=0.0, le=1.0),
    max_score: float | None = Query(default=None, ge=0.0, le=1.0),
    execution_status: Literal["pending", "running", "completed", "failed",
                              "canceled"] | None = Query(default=None),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    try:
        return service.latest_run_report(
            identity, run_id, include_cases, metric_name, min_score, max_score,
            execution_status)
    except ReportError as exc:
        raise _error(exc) from exc


@router.get("/runs/{run_id}/report/versions")
def list_report_versions(
    run_id: str = RUN_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    try:
        return service.report_versions(identity, run_id)
    except ReportError as exc:
        raise _error(exc) from exc


@router.get("/runs/{run_id}/analysis/low-score")
def low_score_cases(
    run_id: str = RUN_ID,
    metric_name: str = Query(min_length=1, max_length=64),
    threshold: float = Query(default=0.5, ge=0.0, le=1.0),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    order: Literal["asc", "desc"] = Query(default="asc"),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    try:
        return service.low_score_cases(
            identity, run_id, metric_name, threshold, page, page_size, order)
    except ReportError as exc:
        raise _error(exc) from exc


@router.get("/runs/{run_id}/analysis/retrieval")
def retrieval_analysis(
    run_id: str = RUN_ID,
    metric_name: str | None = Query(default=None, max_length=64),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    try:
        return service.retrieval_analysis(identity, run_id, metric_name)
    except ReportError as exc:
        raise _error(exc) from exc


@router.get("/reports/{report_id}")
def get_report(
    report_id: str = REPORT_ID,
    include_cases: bool = Query(default=True),
    metric_name: str | None = Query(default=None, max_length=64),
    min_score: float | None = Query(default=None, ge=0.0, le=1.0),
    max_score: float | None = Query(default=None, ge=0.0, le=1.0),
    execution_status: Literal["pending", "running", "completed", "failed",
                              "canceled"] | None = Query(default=None),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    try:
        return service.get_report(identity, report_id, include_cases, metric_name,
                                  min_score, max_score, execution_status)
    except ReportError as exc:
        raise _error(exc) from exc


@router.get("/reports/{report_id}/export")
def export_report(
    report_id: str = REPORT_ID,
    format: Literal["json", "html"] = Query(default="json"),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> Response:
    try:
        report = service.get_report(identity, report_id, include_cases=True)
    except ReportError as exc:
        raise _error(exc) from exc
    return _export(report, format, "report")


@router.get("/comparisons")
def list_comparisons(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    return service.list_comparisons(identity, page, page_size)


@router.get("/comparisons/{comparison_id}")
def get_comparison(
    comparison_id: str = COMPARISON_ID,
    include_cases: bool = Query(default=True),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    try:
        return service.get_comparison(identity, comparison_id, include_cases)
    except ReportError as exc:
        raise _error(exc) from exc


@router.get("/comparisons/{comparison_id}/cases")
def comparison_cases(
    comparison_id: str = COMPARISON_ID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    change: Literal["improved", "regressed", "same", "mixed", "unmatched"] | None = Query(default=None),
    metric_name: str | None = Query(default=None, max_length=64),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> dict:
    try:
        return service.comparison_cases(
            identity, comparison_id, page, page_size, change, metric_name)
    except ReportError as exc:
        raise _error(exc) from exc


@router.get("/comparisons/{comparison_id}/export")
def export_comparison(
    comparison_id: str = COMPARISON_ID,
    format: Literal["json", "html"] = Query(default="json"),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: ReportService = Depends(get_report_service),
) -> Response:
    try:
        report = service.get_comparison(identity, comparison_id, include_cases=True)
    except ReportError as exc:
        raise _error(exc) from exc
    return _export(report, format, "comparison")


def _export(payload: dict, fmt: str, kind: str) -> Response:
    if fmt == "html":
        content = to_html(payload)
        media = "text/html; charset=utf-8"
        suffix = "html"
    else:
        import json
        content = json.dumps(payload, ensure_ascii=False, indent=2)
        media = "application/json; charset=utf-8"
        suffix = "json"
    identifier = payload.get("report_id", "unknown")
    return Response(content=content, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{kind}-{identifier}.{suffix}"'})
