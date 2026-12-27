"""Domain errors raised by the user management service."""

from __future__ import annotations


class UserManagementError(Exception):
    code = "user_management_error"
    status_code = 400

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)


class UserNotFound(UserManagementError):
    code = "not_found"
    status_code = 404


class DuplicateEmail(UserManagementError):
    code = "user_exists"
    status_code = 409


class InvalidPassword(UserManagementError):
    code = "invalid_password"
    status_code = 422


class InvalidDisplayName(UserManagementError):
    code = "invalid_display_name"
    status_code = 422


class InvalidEmail(UserManagementError):
    code = "invalid_email"
    status_code = 422


class InvalidRole(UserManagementError):
    code = "invalid_role"
    status_code = 422


class InvalidStatusTransition(UserManagementError):
    code = "invalid_status_transition"
    status_code = 409


class LastAdminProtected(UserManagementError):
    code = "last_admin_protected"
    status_code = 409


class SelfOperationForbidden(UserManagementError):
    code = "self_operation_forbidden"
    status_code = 409
