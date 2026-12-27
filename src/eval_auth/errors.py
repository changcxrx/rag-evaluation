"""Domain errors raised by the authentication service."""

from __future__ import annotations


class AuthError(Exception):
    code = "auth_error"
    status_code = 401

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)


class InvalidCredentials(AuthError):
    code = "invalid_credentials"


class InvalidAccessToken(AuthError):
    code = "invalid_access_token"


class InvalidRefreshToken(AuthError):
    code = "invalid_refresh_token"


class AccountDisabled(AuthError):
    code = "account_disabled"


class DuplicateUser(AuthError):
    code = "user_exists"
    status_code = 409


class AdminAlreadyExists(AuthError):
    code = "admin_exists"
    status_code = 409


class WorkspaceAccessDenied(AuthError):
    code = "not_found"
    status_code = 404
