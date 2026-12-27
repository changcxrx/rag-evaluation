"""Authenticated worker API for P3.2 scoring tasks and Judge proxying."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Path

from eval_auth.worker import WorkerIdentity, require_worker
from eval_platform.config import Settings, get_settings
from eval_target.crypto import decrypt_credential
from eval_target.errors import TargetError

from .errors import CaseNotFound, RunError
from .judge_client import JudgeUpstreamError, call_judge
from .scoring_schemas import (
    BatchStatusRequest, JudgeRequest, JudgeResponse, ResultsRequest,
    WorkerRunRequest,
)
from .scoring_service import ScoringService

router = APIRouter(prefix="/api/v1/internal", tags=["internal-scoring"])
RUN_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
BATCH_ID = Path(..., min_length=1, max_length=128)


def get_scoring_service() -> ScoringService:
    return ScoringService(get_settings())


def _error(exc: RunError) -> HTTPException:
    return HTTPException(status_code=exc.status_code,
                         detail={"code": exc.code, "message": str(exc)})


def _workspace(worker: WorkerIdentity, workspace_id: str) -> None:
    if worker.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail={
            "code": "worker_workspace_mismatch",
            "message": "worker credential does not belong to this workspace"})


@router.get("/runs/{run_id}/plan")
def get_plan(
    run_id: str = RUN_ID,
    worker: WorkerIdentity = Depends(require_worker),
    service: ScoringService = Depends(get_scoring_service),
) -> dict:
    _workspace(worker, worker.workspace_id)
    try:
        return service.plan(run_id, worker.workspace_id)
    except RunError as exc:
        raise _error(exc) from exc


@router.post("/runs/{run_id}/results")
def post_results(
    payload: ResultsRequest,
    run_id: str = RUN_ID,
    worker: WorkerIdentity = Depends(require_worker),
    service: ScoringService = Depends(get_scoring_service),
) -> dict:
    try:
        return service.persist(run_id, worker.workspace_id,
                               [item.model_dump() for item in payload.cases],
                               payload.worker_id)
    except (RunError, CaseNotFound) as exc:
        raise _error(exc) from exc


@router.post("/runs/{run_id}/complete")
def complete_run(
    payload: WorkerRunRequest,
    run_id: str = RUN_ID,
    worker: WorkerIdentity = Depends(require_worker),
    service: ScoringService = Depends(get_scoring_service),
) -> dict:
    try:
        return service.complete(run_id, worker.workspace_id, payload.worker_id)
    except RunError as exc:
        raise _error(exc) from exc


@router.post("/runs/{run_id}/heartbeat")
def heartbeat_run(
    payload: WorkerRunRequest,
    run_id: str = RUN_ID,
    worker: WorkerIdentity = Depends(require_worker),
    service: ScoringService = Depends(get_scoring_service),
) -> None:
    try:
        service.heartbeat(run_id, worker.workspace_id, payload.worker_id)
    except RunError as exc:
        raise _error(exc) from exc


@router.post("/runs/{run_id}/batches/{batch_id}")
def update_batch(
    payload: BatchStatusRequest,
    run_id: str = RUN_ID,
    batch_id: str = BATCH_ID,
    worker: WorkerIdentity = Depends(require_worker),
    service: ScoringService = Depends(get_scoring_service),
) -> dict:
    try:
        service.mark_batch(run_id, worker.workspace_id, batch_id,
                           payload.status, payload.error)
        return {"run_id": run_id, "batch_id": batch_id, "status": payload.status}
    except RunError as exc:
        raise _error(exc) from exc


@router.post("/judge", response_model=JudgeResponse)
def proxy_judge(
    payload: JudgeRequest,
    worker: WorkerIdentity = Depends(require_worker),
    settings: Settings = Depends(get_settings),
    service: ScoringService = Depends(get_scoring_service),
) -> JudgeResponse:
    try:
        row = service.judge_for_proxy(payload.judge_model_id, worker.workspace_id)
        api_key = None
        if row.get("api_key_ciphertext"):
            api_key = decrypt_credential(settings, str(row["api_key_ciphertext"]))
        params = row.get("params") or {}
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except (TypeError, ValueError):
                params = {}
        if not isinstance(params, dict):
            params = {}
        result = call_judge(
            base_url=str(row["base_url"]), api_key=api_key,
            model_name=str(row["model_name"]), prompt=payload.prompt,
            schema=payload.json_schema, temperature=payload.temperature,
            timeout=float(params.get("timeout") or 120.0),
            max_tokens=int(params["max_tokens"]) if params.get("max_tokens") else None,
        )
    except JudgeUpstreamError as exc:
        raise HTTPException(status_code=502, detail={
            "code": "judge_upstream_error", "message": str(exc)}) from exc
    except TargetError as exc:
        raise HTTPException(status_code=409, detail={
            "code": "judge_credential_unavailable", "message": str(exc)}) from exc
    except RunError as exc:
        raise _error(exc) from exc
    return JudgeResponse(**result)
