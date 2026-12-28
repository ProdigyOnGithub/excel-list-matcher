"""Authentication router (register, login, logout, current user profile)."""

from fastapi import APIRouter, Depends, HTTPException, Response, status

from config import config
from workflow.database import DatabaseInterface
from workflow.routers.dependencies import (
    AUTH_COOKIE_NAME,
    create_access_token,
    get_current_user,
    get_db_service,
)
from workflow.routers.schemas import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from workflow.schemas import UserRecord

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _to_user_response(user: UserRecord) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        created_at=user.created_at,
    )


def _set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=max(60, int(config.jwt_expire_minutes) * 60),
        httponly=True,
        samesite="lax",
        path="/",
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
def register_user(
    payload: RegisterRequest,
    response: Response,
    db: DatabaseInterface = Depends(get_db_service),
) -> TokenResponse:
    try:
        user = db.create_user(
            email=payload.email,
            password=payload.password,
            full_name=payload.full_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    token = create_access_token(subject=str(user.id), extra_claims={"email": user.email})
    _set_auth_cookie(response, token)
    return TokenResponse(access_token=token, user=_to_user_response(user))


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate with email & password to obtain a JWT",
)
def login_user(
    payload: LoginRequest,
    response: Response,
    db: DatabaseInterface = Depends(get_db_service),
) -> TokenResponse:
    user = db.authenticate_user(email=payload.email, password=payload.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    token = create_access_token(subject=str(user.id), extra_claims={"email": user.email})
    _set_auth_cookie(response, token)
    return TokenResponse(access_token=token, user=_to_user_response(user))


@router.post("/logout", summary="Clear browser authentication session cookie")
def logout_user(response: Response):
    response.delete_cookie(key=AUTH_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Return the currently authenticated user",
)
def get_me(user: UserRecord = Depends(get_current_user)) -> UserResponse:
    return _to_user_response(user)
