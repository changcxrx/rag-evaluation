"""Target management HTTP endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status

from eval_auth.dependencies import require_permission
from eval_auth.identity import Identity
from eval_auth.permissions import Permission, WorkspaceAccessDenied
from eval_platform.config import get_settings

from .adapters import ADAPTER_CATALOG
from .errors import TargetCapabilityUnsupported, TargetError
from .models import ExecuteRequest
from .schemas import (
    CatalogResponse,
    CredentialRotateRequest,
    ProbeResponse,
    TargetCreateRequest,
    TargetExecuteRequest,
    TargetExecuteResponse,
    TargetListResponse,
    TargetResponse,
    TargetUpdateRequest,
)
from .service import TargetService

router = APIRouter(prefix="/api/v1/targets", tags=["targets"])
TARGET_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")


def get_target_service() -> TargetService:
    return TargetService(get_settings())


def _meta(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host if request.client else None
    return ip, request.headers.get("user-agent")


def _http_error(exc: TargetError | WorkspaceAccessDenied) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": str(exc)},
    )


@router.get("/adapters/catalog")
def list_adapters(identity: Identity = Depends(require_permission(Permission.VIEW))) -> dict:
    return {"items": [{**item, "capabilities": item["capabilities"]()} for item in ADAPTER_CATALOG.values()]}


@router.get("", response_model=TargetListResponse)
def list_targets(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    query: str | None = Query(default=None, max_length=128),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: TargetService = Depends(get_target_service),
) -> TargetListResponse:
    result = service.list_targets(identity, page, page_size, query)
    return TargetListResponse(
        items=[TargetResponse.from_record(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        pages=result.pages,
    )


@router.post("", response_model=TargetResponse, status_code=status.HTTP_201_CREATED)
def create_target(
    payload: TargetCreateRequest,
    request: Request,
    identity: Identity = Depends(require_permission(Permission.CREATE)),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    ip, user_agent = _meta(request)
    try:
        target = service.create_target(
            identity,
            payload.name,
            payload.description,
            payload.base_url,
            payload.auth_type,
            payload.token.get_secret_value(),
            payload.adapter_name,
            payload.verify_tls,
            payload.timeout_ms,
            payload.max_concurrency,
            ip,
            user_agent,
        )
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return TargetResponse.from_record(target)


@router.get("/{target_id}", response_model=TargetResponse)
def get_target(
    target_id: str = TARGET_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    try:
        target = service.get_target(identity, target_id)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return TargetResponse.from_record(target)


def _update_target(
    payload: TargetUpdateRequest,
    request: Request,
    target_id: str,
    identity: Identity,
    service: TargetService,
) -> TargetResponse:
    ip, user_agent = _meta(request)
    changes = payload.model_dump(exclude_unset=True)
    changes = {
        key: value for key, value in changes.items()
        if value is not None or key == "description"
    }
    try:
        target = service.update_target(identity, target_id, changes, ip, user_agent)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return TargetResponse.from_record(target)


@router.patch("/{target_id}", response_model=TargetResponse)
def patch_target(
    payload: TargetUpdateRequest,
    request: Request,
    target_id: str = TARGET_ID,
    identity: Identity = Depends(require_permission(Permission.UPDATE)),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    return _update_target(payload, request, target_id, identity, service)


@router.put("/{target_id}", response_model=TargetResponse)
def put_target(
    payload: TargetUpdateRequest,
    request: Request,
    target_id: str = TARGET_ID,
    identity: Identity = Depends(require_permission(Permission.UPDATE)),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    return _update_target(payload, request, target_id, identity, service)


@router.delete("/{target_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_target(
    request: Request,
    target_id: str = TARGET_ID,
    identity: Identity = Depends(require_permission(Permission.DELETE)),
    service: TargetService = Depends(get_target_service),
) -> Response:
    ip, user_agent = _meta(request)
    try:
        service.delete_target(identity, target_id, ip, user_agent)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{target_id}/test", response_model=ProbeResponse)
def test_target(
    request: Request,
    target_id: str = TARGET_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: TargetService = Depends(get_target_service),
) -> ProbeResponse:
    ip, user_agent = _meta(request)
    try:
        result = service.probe(identity, target_id, False, ip, user_agent)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return ProbeResponse.from_record(target_id, result)


@router.post("/{target_id}/probe", response_model=ProbeResponse)
def probe_target(
    request: Request,
    target_id: str = TARGET_ID,
    identity: Identity = Depends(require_permission(Permission.UPDATE)),
    service: TargetService = Depends(get_target_service),
) -> ProbeResponse:
    ip, user_agent = _meta(request)
    try:
        result = service.probe(identity, target_id, True, ip, user_agent)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return ProbeResponse.from_record(target_id, result)


@router.get("/{target_id}/chats", response_model=CatalogResponse)
def list_chats(
    target_id: str = TARGET_ID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: TargetService = Depends(get_target_service),
) -> CatalogResponse:
    try:
        result = service.list_chats(identity, target_id, page, page_size)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return CatalogResponse(**result)


@router.get("/{target_id}/chats/{chat_id}")
def get_chat(
    target_id: str = TARGET_ID,
    chat_id: str = Path(..., min_length=1, max_length=128),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: TargetService = Depends(get_target_service),
) -> dict:
    try:
        return service.get_chat(identity, target_id, chat_id)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc


@router.get("/{target_id}/kbs", response_model=CatalogResponse)
def list_kbs(
    target_id: str = TARGET_ID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: TargetService = Depends(get_target_service),
) -> CatalogResponse:
    try:
        result = service.list_kbs(identity, target_id, page, page_size)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return CatalogResponse(**result)


@router.get("/{target_id}/kbs/{kb_id}")
def get_kb(
    target_id: str = TARGET_ID,
    kb_id: str = Path(..., min_length=1, max_length=128),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: TargetService = Depends(get_target_service),
) -> dict:
    try:
        return service.get_kb(identity, target_id, kb_id)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc


@router.get("/{target_id}/chunks/{chunk_id}")
def get_chunk(
    target_id: str = TARGET_ID,
    chunk_id: str = Path(..., min_length=1, max_length=128),
    kb_id: str | None = Query(default=None, max_length=128),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
) -> dict:
    del target_id, chunk_id, kb_id, identity
    exc = TargetCapabilityUnsupported("legacy target does not expose chunk lookup")
    raise _http_error(exc)


@router.post("/{target_id}/credentials:rotate", response_model=TargetResponse)
def rotate_credential(
    payload: CredentialRotateRequest,
    request: Request,
    target_id: str = TARGET_ID,
    identity: Identity = Depends(require_permission(Permission.UPDATE)),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    ip, user_agent = _meta(request)
    try:
        target = service.rotate_credential(
            identity, target_id, payload.token.get_secret_value(), ip, user_agent
        )
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return TargetResponse.from_record(target)


@router.post("/{target_id}/execute", response_model=TargetExecuteResponse)
def execute_target(
    payload: TargetExecuteRequest,
    request: Request,
    target_id: str = TARGET_ID,
    identity: Identity = Depends(require_permission(Permission.CREATE)),
    service: TargetService = Depends(get_target_service),
) -> TargetExecuteResponse:
    ip, user_agent = _meta(request)
    execute = ExecuteRequest(
        request_id=payload.request_id or f"eval_{uuid.uuid4().hex}",
        chat_id=payload.chat_id,
        question=payload.question,
        include_evidence=payload.include_evidence,
        timeout_ms=payload.timeout_ms,
    )
    try:
        result = service.execute(identity, target_id, execute, ip, user_agent)
    except (TargetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return TargetExecuteResponse.from_record(result)
