"""Dataset management HTTP endpoints."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)

from eval_auth.dependencies import require_permission
from eval_auth.identity import Identity
from eval_auth.permissions import Permission, WorkspaceAccessDenied
from eval_platform.config import get_settings

from .errors import DatasetError, DatasetImportError
from .schemas import (
    DatasetCreateRequest,
    DatasetHashResponse,
    DatasetListResponse,
    DatasetResponse,
    DatasetUpdateRequest,
    DatasetVersionResponse,
    SampleListResponse,
    VersionListResponse,
)
from .service import MAX_FILE_SIZE, DatasetService

router = APIRouter(prefix="/api/v1/datasets", tags=["datasets"])

DATASET_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
VERSION_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")


def get_dataset_service() -> DatasetService:
    return DatasetService(get_settings())


def _request_meta(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host if request.client else None
    return ip, request.headers.get("user-agent")


def _http_error(exc: DatasetError | WorkspaceAccessDenied) -> HTTPException:
    detail: str | dict = exc.code
    if isinstance(exc, DatasetImportError):
        detail = exc.as_detail()
        detail["code"] = exc.code
    return HTTPException(status_code=exc.status_code, detail=detail)


@router.get("", response_model=DatasetListResponse)
def list_datasets(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    query: str | None = Query(default=None, max_length=128),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: DatasetService = Depends(get_dataset_service),
) -> DatasetListResponse:
    result = service.list_datasets(identity, page, page_size, query)
    return DatasetListResponse(
        items=[DatasetResponse.from_record(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        pages=result.pages,
    )


@router.post(
    "", response_model=DatasetResponse, status_code=status.HTTP_201_CREATED
)
def create_dataset(
    payload: DatasetCreateRequest,
    request: Request,
    identity: Identity = Depends(require_permission(Permission.CREATE)),
    service: DatasetService = Depends(get_dataset_service),
) -> DatasetResponse:
    ip, user_agent = _request_meta(request)
    try:
        dataset = service.create_dataset(
            identity, payload.name, payload.description, ip, user_agent
        )
    except (DatasetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return DatasetResponse.from_record(dataset)


@router.get("/{dataset_id}", response_model=DatasetResponse)
def get_dataset(
    dataset_id: str = DATASET_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: DatasetService = Depends(get_dataset_service),
) -> DatasetResponse:
    try:
        dataset = service.get_dataset(identity, dataset_id)
    except (DatasetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return DatasetResponse.from_record(dataset)


def _update_dataset(
    payload: DatasetUpdateRequest,
    request: Request,
    dataset_id: str,
    identity: Identity,
    service: DatasetService,
) -> DatasetResponse:
    ip, user_agent = _request_meta(request)
    try:
        dataset = service.update_dataset(
            identity,
            dataset_id,
            name=payload.name,
            description=payload.description,
            ip=ip,
            user_agent=user_agent,
        )
    except (DatasetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return DatasetResponse.from_record(dataset)


@router.patch("/{dataset_id}", response_model=DatasetResponse)
def patch_dataset(
    payload: DatasetUpdateRequest,
    request: Request,
    dataset_id: str = DATASET_ID,
    identity: Identity = Depends(require_permission(Permission.UPDATE)),
    service: DatasetService = Depends(get_dataset_service),
) -> DatasetResponse:
    return _update_dataset(payload, request, dataset_id, identity, service)


@router.put("/{dataset_id}", response_model=DatasetResponse)
def put_dataset(
    payload: DatasetUpdateRequest,
    request: Request,
    dataset_id: str = DATASET_ID,
    identity: Identity = Depends(require_permission(Permission.UPDATE)),
    service: DatasetService = Depends(get_dataset_service),
) -> DatasetResponse:
    return _update_dataset(payload, request, dataset_id, identity, service)


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(
    request: Request,
    dataset_id: str = DATASET_ID,
    identity: Identity = Depends(require_permission(Permission.DELETE)),
    service: DatasetService = Depends(get_dataset_service),
) -> Response:
    ip, user_agent = _request_meta(request)
    try:
        service.delete_dataset(identity, dataset_id, ip, user_agent)
    except (DatasetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{dataset_id}/hash", response_model=DatasetHashResponse)
def get_dataset_hash(
    dataset_id: str = DATASET_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: DatasetService = Depends(get_dataset_service),
) -> DatasetHashResponse:
    try:
        version_no, dataset_hash = service.get_hash(identity, dataset_id)
    except (DatasetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return DatasetHashResponse(
        dataset_id=dataset_id,
        latest_version_no=version_no,
        dataset_hash=dataset_hash,
    )


@router.post(
    "/{dataset_id}/versions",
    response_model=DatasetVersionResponse,
    status_code=status.HTTP_201_CREATED,
)
def import_dataset_version(
    request: Request,
    dataset_id: str = DATASET_ID,
    file: UploadFile = File(...),
    comment: str | None = Form(default=None, max_length=512),
    identity: Identity = Depends(require_permission(Permission.CREATE)),
    service: DatasetService = Depends(get_dataset_service),
) -> DatasetVersionResponse:
    ip, user_agent = _request_meta(request)
    try:
        payload = file.file.read(MAX_FILE_SIZE + 1)
        version = service.import_file(
            identity,
            dataset_id,
            file.filename or "",
            payload,
            comment,
            ip,
            user_agent,
        )
    except (DatasetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    finally:
        file.file.close()
    return DatasetVersionResponse.from_record(version)


@router.get("/{dataset_id}/versions", response_model=VersionListResponse)
def list_dataset_versions(
    dataset_id: str = DATASET_ID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: DatasetService = Depends(get_dataset_service),
) -> VersionListResponse:
    try:
        result = service.list_versions(identity, dataset_id, page, page_size)
    except (DatasetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return VersionListResponse.from_page(result)


@router.get(
    "/{dataset_id}/versions/{version_id}", response_model=DatasetVersionResponse
)
def get_dataset_version(
    dataset_id: str = DATASET_ID,
    version_id: str = VERSION_ID,
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: DatasetService = Depends(get_dataset_service),
) -> DatasetVersionResponse:
    try:
        version = service.get_version(identity, dataset_id, version_id)
    except (DatasetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return DatasetVersionResponse.from_record(version)


@router.get(
    "/{dataset_id}/versions/{version_id}/samples", response_model=SampleListResponse
)
@router.get(
    "/{dataset_id}/versions/{version_id}/cases",
    response_model=SampleListResponse,
    include_in_schema=False,
)
def list_dataset_samples(
    dataset_id: str = DATASET_ID,
    version_id: str = VERSION_ID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    identity: Identity = Depends(require_permission(Permission.VIEW)),
    service: DatasetService = Depends(get_dataset_service),
) -> SampleListResponse:
    try:
        result = service.list_samples(
            identity, dataset_id, version_id, page, page_size
        )
    except (DatasetError, WorkspaceAccessDenied) as exc:
        raise _http_error(exc) from exc
    return SampleListResponse.from_page(result)
