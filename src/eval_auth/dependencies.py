"""Framework dependencies for server-side identity and permission checks."""

from __future__ import annotations

import secrets
import uuid

from fastapi import Depends, HTTPException, Request

from eval_platform.config import get_settings

from .errors import AuthError
from .identity import Identity
from .permissions import Permission, Role, has_permission
from .service import AuthService


def get_auth_service() -> AuthService:
    return AuthService(get_settings())


def get_current_identity(
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> Identity:
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=401,
            detail="unauthenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return service.authenticate_access(token.strip())
    except AuthError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.code,
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_workbench_identity(
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> Identity:
    """Use a dedicated, non-admin actor for the loopback web proxy."""
    key = request.app.state.settings.workbench_key
    supplied = request.headers.get("X-Eval-Workbench-Key", "")
    if not key or not secrets.compare_digest(supplied.encode(), key.get_secret_value().encode()):
        raise HTTPException(status_code=401, detail="unauthenticated")
    if request.method not in {"GET", "HEAD"} and request.headers.get("X-Requested-With") != "XMLHttpRequest":
        raise HTTPException(status_code=403, detail="forbidden")
    workspace_id = service.workbench_workspace()
    if not workspace_id:
        raise HTTPException(status_code=403, detail="workspace_unavailable")
    return Identity(
        user_id=uuid.uuid5(uuid.NAMESPACE_URL, f"rag-eval://{workspace_id}/workbench").hex,
        workspace_id=workspace_id,
        role=Role.EDITOR,
        auth_type="workbench",
    )


def require_permission(permission: Permission):
    def dependency(
        identity: Identity = Depends(get_current_identity),
    ) -> Identity:
        if not has_permission(identity.role, permission):
            raise HTTPException(status_code=403, detail="forbidden")
        return identity

    return dependency
