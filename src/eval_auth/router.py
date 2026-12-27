"""Authentication HTTP endpoints."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from .dependencies import get_auth_service, get_current_identity
from .errors import AccountDisabled, AuthError, InvalidCredentials, InvalidRefreshToken
from .schemas import LoginRequest, TokenResponse, UserResponse
from .service import AuthService

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

REFRESH_COOKIE = "eval_refresh_token"
CSRF_COOKIE = "eval_csrf_token"
CSRF_HEADER = "X-CSRF-Token"
COOKIE_PATH = "/api/v1/auth"
CSRF_COOKIE_PATH = "/"


def _request_meta(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host if request.client else None
    return ip, request.headers.get("user-agent")


def _set_auth_cookies(
    response: Response,
    refresh_token: str,
    csrf_token: str,
    settings,
) -> None:
    common = {
        "secure": settings.auth_cookie_secure,
        "samesite": "strict",
        "max_age": settings.jwt_refresh_ttl,
    }
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=refresh_token,
        httponly=True,
        path=COOKIE_PATH,
        **common,
    )
    response.set_cookie(
        key=CSRF_COOKIE,
        value=csrf_token,
        httponly=False,
        path=CSRF_COOKIE_PATH,
        **common,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def _clear_auth_cookies(response: Response, settings) -> None:
    for key, path in (
        (REFRESH_COOKIE, COOKIE_PATH),
        (CSRF_COOKIE, CSRF_COOKIE_PATH),
    ):
        response.delete_cookie(
            key=key,
            path=path,
            secure=settings.auth_cookie_secure,
            samesite="strict",
        )


def require_csrf(request: Request) -> None:
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get(CSRF_HEADER)
    if not cookie or not header or not secrets.compare_digest(cookie, header):
        raise HTTPException(status_code=403, detail="csrf_failed")


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    ip, user_agent = _request_meta(request)
    try:
        session = service.login(
            payload.email,
            payload.password.get_secret_value(),
            ip,
            user_agent,
        )
    except InvalidCredentials as exc:
        raise HTTPException(status_code=401, detail=exc.code) from exc
    _set_auth_cookies(
        response,
        session.refresh_token,
        secrets.token_urlsafe(32),
        request.app.state.settings,
    )
    return TokenResponse(
        access_token=session.access_token,
        expires_in=session.expires_in,
        user=UserResponse.from_record(session.user),
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    _: None = Depends(require_csrf),
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    ip, user_agent = _request_meta(request)
    try:
        session = service.refresh(
            request.cookies.get(REFRESH_COOKIE), ip, user_agent
        )
    except (InvalidRefreshToken, AccountDisabled) as exc:
        raise HTTPException(status_code=401, detail=exc.code) from exc
    _set_auth_cookies(
        response,
        session.refresh_token,
        secrets.token_urlsafe(32),
        request.app.state.settings,
    )
    return TokenResponse(
        access_token=session.access_token,
        expires_in=session.expires_in,
        user=UserResponse.from_record(session.user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    _: None = Depends(require_csrf),
    service: AuthService = Depends(get_auth_service),
) -> Response:
    service.logout(request.cookies.get(REFRESH_COOKIE))
    _clear_auth_cookies(response, request.app.state.settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=UserResponse)
def me(
    identity=Depends(get_current_identity),
    service: AuthService = Depends(get_auth_service),
) -> UserResponse:
    try:
        user = service.get_user(identity)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc
    return UserResponse.from_record(user)
