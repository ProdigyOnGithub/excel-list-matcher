"""Authentication, multi-workspace membership, team access, activity, and billing overview routes."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status

from config import config, get_config
from workflow.database import DatabaseInterface
from workflow.mail import MailProvider
from workflow.routers.dependencies import (
    AUTH_COOKIE_NAME,
    create_access_token,
    get_current_user,
    get_db_service,
    get_email_sender,
    get_optional_workspace_id,
    raise_workspace_http_error,
)
from workflow.routers.schemas import (
    LoginRequest,
    OtpRequestPayload,
    OtpRequestResponse,
    OtpVerifyPayload,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from workflow.schemas import UserRecord, WorkspaceError

auth_routes = APIRouter(prefix="/auth", tags=["Authentication"])
account_routes = APIRouter(prefix="/api", tags=["Workspace & Account"])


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


def _otp_hmac_key() -> bytes:
    secret = (get_config(env_file=None).jwt_secret or config.jwt_secret or "").strip()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT_SECRET is not configured",
        )
    return secret.encode("utf-8")


def _hash_otp_code(email: str, purpose: str, code: str) -> str:
    payload = f"{email.strip().lower()}:{purpose}:{code.strip()}".encode("utf-8")
    return hmac.new(_otp_hmac_key(), payload, hashlib.sha256).hexdigest()


@auth_routes.post(
    "/otp/request",
    response_model=OtpRequestResponse,
    summary="Generate a 6-digit verification code and send it to the user's email",
)
def request_email_otp(
    payload: OtpRequestPayload,
    db: DatabaseInterface = Depends(get_db_service),
    mailer: MailProvider = Depends(get_email_sender),
) -> OtpRequestResponse:
    clean_email = str(payload.email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter a valid work email address.",
        )

    cfg = get_config(env_file=None)
    code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = _hash_otp_code(clean_email, "login", code)
    expire_minutes = max(1, int(cfg.otp_expire_minutes or 10))
    cooldown_seconds = max(0, int(cfg.otp_resend_cooldown_seconds or 60))
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=expire_minutes)

    def _clear_unissued_otp() -> None:
        try:
            db.verify_and_consume_auth_otp(
                email=clean_email,
                code=code,
                verify_fn=lambda a, b: a == code,
                purpose="login",
            )
        except Exception:
            pass

    try:
        db.create_auth_otp(
            email=clean_email,
            code_hash=code_hash,
            expires_at=expires_at,
            max_attempts=max(1, int(cfg.otp_max_attempts or 5)),
            cooldown_seconds=cooldown_seconds,
            purpose="login",
        )
        delivery = mailer.send_otp(
            to_email=clean_email, code=code, expire_minutes=expire_minutes
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)
    except RuntimeError as exc:
        _clear_unissued_otp()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except Exception as exc:
        _clear_unissued_otp()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to send verification email: {exc}",
        ) from exc

    return OtpRequestResponse(
        ok=True,
        email=clean_email,
        expires_in_seconds=expire_minutes * 60,
        cooldown_seconds=cooldown_seconds,
        delivery=delivery,
    )


@auth_routes.post(
    "/otp/verify",
    response_model=TokenResponse,
    summary="Verify email OTP and issue an authenticated JWT session",
)
def verify_email_otp(
    payload: OtpVerifyPayload,
    response: Response,
    db: DatabaseInterface = Depends(get_db_service),
) -> TokenResponse:
    clean_email = str(payload.email or "").strip().lower()
    clean_code = str(payload.code or "").strip()

    def _verifier(submitted_code: str, expected_hash: str) -> bool:
        candidate = _hash_otp_code(clean_email, "login", submitted_code)
        return hmac.compare_digest(candidate, expected_hash)

    try:
        db.verify_and_consume_auth_otp(
            email=clean_email,
            code=clean_code,
            verify_fn=_verifier,
            purpose="login",
        )
        user = db.get_or_create_email_user(
            email=clean_email, full_name=payload.full_name
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)

    token = create_access_token(subject=str(user.id), extra_claims={"email": user.email})
    _set_auth_cookie(response, token)
    return TokenResponse(access_token=token, user=_to_user_response(user))


@auth_routes.post(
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


@auth_routes.post(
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


@auth_routes.post("/logout", summary="Clear browser authentication session cookie")
def logout_user(response: Response):
    response.delete_cookie(key=AUTH_COOKIE_NAME, path="/")
    return {"ok": True}


@auth_routes.get(
    "/me",
    response_model=UserResponse,
    summary="Return the currently authenticated user",
)
def get_me(user: UserRecord = Depends(get_current_user)) -> UserResponse:
    return _to_user_response(user)


# --- Workspace & Account Management (/api/account/*, /api/team, /api/activity) ---


@account_routes.get("/account/workspaces", summary="List workspaces accessible to the signed-in user")
def list_account_workspaces(
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return {"workspaces": db.list_user_workspaces(user)}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.post(
    "/account/workspaces/create",
    status_code=status.HTTP_201_CREATED,
    summary="Create a new workspace and assign current user as owner",
)
def create_account_workspace(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        ws = db.create_workspace(
            user=user,
            full_name=str(payload.get("full_name") or user.full_name or ""),
            workspace_name=str(payload.get("workspace_name") or payload.get("name") or ""),
        )
        return {"workspace": ws}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.get("/account/me", summary="Return active workspace and member profile")
def get_account_me(
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        ctx = db.get_workspace_context(user, workspace_id=workspace_id)
        return {
            "user": _to_user_response(user).model_dump(),
            "workspace": ctx["workspace"],
            "member": ctx["member"],
        }
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.post("/account/bootstrap", summary="Return initial workspace payload for UI hydration")
def bootstrap_account(
    payload: Optional[Dict[str, Any]] = Body(default=None),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        target_ws = workspace_id or (payload.get("workspace_id") if payload else None)
        ctx = db.get_workspace_context(user, workspace_id=target_ws)
        return {
            "user": _to_user_response(user).model_dump(),
            "workspace": ctx["workspace"],
            "member": ctx["member"],
            "templates": db.list_workspace_templates(user, workspace_id=ctx["workspace"]["id"]),
            "runs": db.list_catalog_runs(user, workspace_id=ctx["workspace"]["id"])["runs"],
            "accounts": db.list_workspace_marketplace_accounts(user, workspace_id=ctx["workspace"]["id"]),
        }
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.get("/team", summary="List team members in the active workspace")
def list_team(
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return db.list_workspace_team(user, workspace_id=workspace_id)
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.post("/team", status_code=status.HTTP_201_CREATED, summary="Invite or add a teammate")
def invite_team_member(
    request: Request,
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
    mailer: MailProvider = Depends(get_email_sender),
):
    try:
        ctx = db.get_workspace_context(user, workspace_id=workspace_id)
        member = db.invite_workspace_member(
            user=user,
            email=str(payload.get("email") or ""),
            full_name=str(payload.get("full_name") or ""),
            role=str(payload.get("role") or "editor"),
            marketplace_keys=list(payload.get("marketplace_keys") or []),
            workspace_id=workspace_id,
        )
        login_url = str(request.base_url).rstrip("/") + "/login"
        email_sent = mailer.send_invite(
            to_email=member["email"],
            workspace_name=ctx["workspace"]["name"],
            inviter_email=user.email,
            login_url=login_url,
        )
        return {"member": member, "email_sent": email_sent, "invite_url": login_url}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.patch("/team", summary="Update teammate role, status, or marketplace permissions")
def update_team_member(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        member = db.update_workspace_member(
            user=user,
            member_id=str(payload.get("id") or ""),
            role=payload.get("role"),
            marketplace_keys=payload.get("marketplace_keys"),
            status=payload.get("status"),
            full_name=payload.get("full_name"),
            workspace_id=workspace_id,
        )
        return {"member": member}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.delete("/team", summary="Remove a teammate from the workspace")
def remove_team_member(
    payload: Optional[Dict[str, Any]] = Body(default=None),
    member_id: Optional[str] = Query(default=None, alias="id"),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    target_id = str(member_id or (payload.get("id") if payload else "") or "").strip()
    try:
        return db.remove_workspace_member(user, member_id=target_id, workspace_id=workspace_id)
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.get("/activity", summary="List workspace audit activity log")
def get_workspace_activity(
    limit: int = Query(80, ge=1, le=300),
    action: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None, alias="from"),
    date_to: Optional[str] = Query(default=None, alias="to"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return db.list_workspace_activity(
            user=user,
            limit=limit,
            action_filter=action,
            q=q,
            date_from=date_from,
            date_to=date_to,
            page=page,
            page_size=page_size,
            workspace_id=workspace_id,
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.post("/activity", status_code=status.HTTP_201_CREATED, summary="Record workspace activity")
def post_workspace_activity(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        ev = db.record_workspace_activity(
            user=user,
            action=str(payload.get("action") or "activity"),
            target_type=payload.get("target_type"),
            target_id=payload.get("target_id"),
            details=payload.get("details"),
            workspace_id=workspace_id,
        )
        return {"event": ev}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


# --- Deferred Commercial / Platform Endpoints (Safe Workspace Overview) ---


@account_routes.get("/platform/admin/me", summary="Check whether user holds platform admin role")
def get_platform_admin_me(user: UserRecord = Depends(get_current_user)):
    return {"is_platform_admin": False, "email": user.email}


@account_routes.get("/billing", summary="Return current workspace usage & Freemium overview")
def get_workspace_billing(
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        ctx = db.get_workspace_context(user, workspace_id=workspace_id)
        ws_id = ctx["workspace"]["id"]
        reports = db.list_report_exports(user, limit=200, workspace_id=ws_id)
        runs_summary = db.list_catalog_runs(user, summary_only=True, workspace_id=ws_id)
        media_summary = db.get_media_summary(user, workspace_id=ws_id)
        stored_bytes = sum(int(r.get("file_size") or 0) for r in reports)
        now = datetime.now(timezone.utc)
        next_month = (now.replace(day=28) + timedelta(days=4)).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        ) - timedelta(seconds=1)
        entitlements = {
            "report_retention_months": 1,
            "activity_history_days": 30,
            "conversion_credits": None,
            "ai_image_credits": None,
            "marketplaces": None,
            "team_seats": None,
            "storage_gb": None,
            "workspaces": None,
        }
        owner_email = str(ctx["workspace"].get("owner_email") or "").strip()
        owner_user = db.get_user_by_email(owner_email) if owner_email else None
        primary_admin = {
            "full_name": (
                (owner_user.full_name if owner_user and owner_user.full_name else "")
                or (
                    ctx["member"].get("full_name")
                    if ctx["member"]["role"] == "owner"
                    else ""
                )
                or "Workspace Owner"
            ),
            "email": owner_email
            or (
                ctx["member"].get("email")
                if ctx["member"]["role"] == "owner"
                else ""
            ),
        }
        beta_plan_description = (
            "Controlled beta workspace plan. Paid plan pricing, payment collection, "
            "and numeric usage quotas are not yet enabled."
        )
        return {
            "is_owner": ctx["member"]["role"] == "owner",
            "primary_admin": primary_admin,
            "plan": {
                "code": "free",
                "name": "Freemium",
                "price_paise": 0,
                "monthly_price_paise": 0,
                "description": beta_plan_description,
            },
            "subscription": {
                "subscription_status": "active",
                "current_period_end": next_month.isoformat(),
            },
            "entitlements": entitlements,
            "report_archive_extension_months": 0,
            "report_storage": {
                "report_count": len(reports),
                "stored_bytes": stored_bytes,
            },
            "usage": [
                {
                    "meter_code": "conversion_credit",
                    "quantity": int(runs_summary["summary"].get("total_products") or 0),
                },
                {
                    "meter_code": "ai_image_generation",
                    "quantity": int(media_summary["stats"].get("generated") or 0),
                },
            ],
            "plans": [
                {
                    "plan_code": "free",
                    "name": "Freemium",
                    "price_paise": 0,
                    "monthly_price_paise": 0,
                    "description": beta_plan_description,
                    "is_public": True,
                    "is_active": True,
                    "entitlements": entitlements,
                }
            ],
            "addons": [
                {
                    "addon_code": "extended_report_archive",
                    "extension_months": 6,
                    "price_paise": None,
                    "enabled": False,
                }
            ],
            "pending_requests": [],
            "billing_profile": {},
        }
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@account_routes.get("/invoices", summary="List workspace invoices")
def list_workspace_invoices(
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        db.get_workspace_context(user, workspace_id=workspace_id)
        return {"invoices": []}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


router = APIRouter()
router.include_router(auth_routes)
router.include_router(account_routes)
