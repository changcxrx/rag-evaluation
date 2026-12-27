"""User management HTTP endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status

from eval_auth.dependencies import require_permission
from eval_auth.identity import Identity
from eval_auth.permissions import Permission, Role, WorkspaceAccessDenied
from eval_platform.config import get_settings

from .errors import UserManagementError
from .schemas import (
    PasswordResetRequest,
    UserCreateRequest,
    UserListResponse,
    UserResponse,
    UserUpdateRequest,
)
from .service import UserService

router = APIRouter(prefix="/api/v1/users", tags=["users"])

USER_ID = Path(..., min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")


def get_user_service() -> UserService:
    return UserService(get_settings())


def _request_meta(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host if request.client else None
    return ip, request.headers.get("user-agent")


def _http_error(exc: UserManagementError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.code)


def _workspace_error(exc: WorkspaceAccessDenied) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.code)


@router.get("", response_model=UserListResponse)
def list_users(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    email: str | None = Query(default=None, max_length=255),
    role: Role | None = Query(default=None),
    user_status: int | None = Query(default=None, alias="status", ge=0, le=1),
    identity: Identity = Depends(require_permission(Permission.MANAGE_USERS)),
    service: UserService = Depends(get_user_service),
) -> UserListResponse:
    result = service.list_users(
        identity,
        page=page,
        page_size=page_size,
        email=email,
        role=role,
        status=user_status,
    )
    return UserListResponse(
        items=[UserResponse.from_record(item) for item in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
        pages=result.pages,
    )


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateRequest,
    request: Request,
    identity: Identity = Depends(require_permission(Permission.MANAGE_USERS)),
    service: UserService = Depends(get_user_service),
) -> UserResponse:
    ip, user_agent = _request_meta(request)
    try:
        user = service.create_user(
            identity,
            payload.email,
            payload.display_name,
            payload.password.get_secret_value(),
            payload.role,
            ip,
            user_agent,
        )
    except (UserManagementError, WorkspaceAccessDenied) as exc:
        raise (
            _http_error(exc)
            if isinstance(exc, UserManagementError)
            else _workspace_error(exc)
        ) from exc
    return UserResponse.from_record(user)


@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: str = USER_ID,
    identity: Identity = Depends(require_permission(Permission.MANAGE_USERS)),
    service: UserService = Depends(get_user_service),
) -> UserResponse:
    try:
        user = service.get_user(identity, user_id)
    except UserManagementError as exc:
        raise _http_error(exc) from exc
    return UserResponse.from_record(user)


@router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    payload: UserUpdateRequest,
    request: Request,
    user_id: str = USER_ID,
    identity: Identity = Depends(require_permission(Permission.MANAGE_USERS)),
    service: UserService = Depends(get_user_service),
) -> UserResponse:
    ip, user_agent = _request_meta(request)
    try:
        user = service.update_user(
            identity,
            user_id,
            display_name=payload.display_name,
            email=payload.email,
            role=payload.role,
            ip=ip,
            user_agent=user_agent,
        )
    except (UserManagementError, WorkspaceAccessDenied) as exc:
        raise (
            _http_error(exc)
            if isinstance(exc, UserManagementError)
            else _workspace_error(exc)
        ) from exc
    return UserResponse.from_record(user)


@router.post("/{user_id}/disable", response_model=UserResponse)
def disable_user(
    request: Request,
    user_id: str = USER_ID,
    identity: Identity = Depends(require_permission(Permission.MANAGE_USERS)),
    service: UserService = Depends(get_user_service),
) -> UserResponse:
    ip, user_agent = _request_meta(request)
    try:
        user = service.disable_user(identity, user_id, ip, user_agent)
    except UserManagementError as exc:
        raise _http_error(exc) from exc
    return UserResponse.from_record(user)


@router.post("/{user_id}/enable", response_model=UserResponse)
def enable_user(
    request: Request,
    user_id: str = USER_ID,
    identity: Identity = Depends(require_permission(Permission.MANAGE_USERS)),
    service: UserService = Depends(get_user_service),
) -> UserResponse:
    ip, user_agent = _request_meta(request)
    try:
        user = service.enable_user(identity, user_id, ip, user_agent)
    except UserManagementError as exc:
        raise _http_error(exc) from exc
    return UserResponse.from_record(user)


@router.post("/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    payload: PasswordResetRequest,
    request: Request,
    user_id: str = USER_ID,
    identity: Identity = Depends(require_permission(Permission.MANAGE_USERS)),
    service: UserService = Depends(get_user_service),
) -> Response:
    ip, user_agent = _request_meta(request)
    try:
        service.reset_password(
            identity,
            user_id,
            payload.new_password.get_secret_value(),
            ip,
            user_agent,
        )
    except UserManagementError as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
