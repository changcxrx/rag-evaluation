"""Pydantic request and response schemas for authentication."""

from __future__ import annotations

from pydantic import BaseModel, Field, SecretStr, field_validator

from .service import UserRecord


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=255)
    password: SecretStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not value or len(value) > 255:
            raise ValueError("account must contain 1–255 characters")
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if not 1 <= len(raw) <= 1024:
            raise ValueError("password must be between 1 and 1024 characters")
        return value


class UserResponse(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    workspace_id: str

    @classmethod
    def from_record(cls, user: UserRecord) -> "UserResponse":
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            workspace_id=user.workspace_id,
        )


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse
