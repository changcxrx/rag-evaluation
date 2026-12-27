"""Role permissions and workspace ownership guards."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .identity import Identity


class Role(str, Enum):
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


class Permission(str, Enum):
    VIEW = "view"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    MANAGE_USERS = "user_manage"
    MANAGE_SYSTEM = "system_manage"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.EDITOR: frozenset(
        {
            Permission.VIEW,
            Permission.CREATE,
            Permission.UPDATE,
            Permission.DELETE,
        }
    ),
    Role.VIEWER: frozenset({Permission.VIEW}),
}


class WorkspaceAccessDenied(Exception):
    code = "not_found"
    status_code = 404


def has_permission(role: Role | str, permission: Permission | str) -> bool:
    try:
        parsed_role = role if isinstance(role, Role) else Role(role)
        parsed_permission = (
            permission
            if isinstance(permission, Permission)
            else Permission(permission)
        )
    except ValueError:
        return False
    return parsed_permission in ROLE_PERMISSIONS[parsed_role]


def ensure_workspace_access(identity: Identity, workspace_id: str) -> None:
    if not workspace_id or identity.workspace_id != workspace_id:
        raise WorkspaceAccessDenied()
