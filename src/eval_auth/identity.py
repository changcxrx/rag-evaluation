"""Authenticated request identity."""

from __future__ import annotations

from dataclasses import dataclass

from .permissions import Role


@dataclass(frozen=True)
class Identity:
    user_id: str
    workspace_id: str
    role: Role
    auth_type: str = "access_token"
