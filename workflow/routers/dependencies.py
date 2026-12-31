"""Shared FastAPI dependencies, JWT + cookie auth helpers, and lazy runtime service wiring."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
from pathlib import Path
from typing import Any, BinaryIO, Dict, Optional, Tuple

from fastapi import Cookie, Depends, Header, HTTPException, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from config import config
from workflow.database import DatabaseInterface, PostgresDatabase
from workflow.engine import MappingEngine
from workflow.image_pipeline import (
    ImageGenerationPipeline,
    ImgBBImageHost,
    LocalDiskImageHost,
    NanoBananaAngleGenerator,
    SKUImageGenerationService,
)
from workflow.mail import MailProvider, ResendMailProvider
from workflow.suggester import (
    AmazonKnowledgePack,
    MappingSuggester,
    MyntraKnowledgePack,
)
from workflow.templates import ExcelWriter, TemplateParser
from workflow.transforms import create_default_registry
from workflow.schemas import UserRecord, WorkspaceError

AUTH_COOKIE_NAME = "catazo_token"
security = HTTPBearer(auto_error=False)


@lru_cache(maxsize=1)
def get_db_service() -> DatabaseInterface:
    """Return the configured PostgresDatabase singleton (overrideable in tests)."""
    return PostgresDatabase()


def get_optional_workspace_id(
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-Id"),
) -> Optional[str]:
    """Read optional active workspace ID header sent by the Catazo web app."""
    cleaned = str(x_workspace_id or "").strip()
    return cleaned or None


def raise_workspace_http_error(exc: WorkspaceError) -> None:
    """Convert domain WorkspaceError into a FastAPI HTTPException."""
    raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


def file_digest_and_size(path: Path) -> Tuple[str, int]:
    """Compute SHA-256 hex digest and byte size for a file on disk."""
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest(), path.stat().st_size


def read_file_obj_with_limit(
    file_obj: BinaryIO,
    max_mb: int,
    label: str = "File",
) -> bytes:
    """Read a synchronous file-like object enforcing a byte limit matching frontend rules."""
    limit_mb = max(1, int(max_mb))
    max_bytes = limit_mb * 1024 * 1024
    chunks = []
    total = 0
    while True:
        chunk = file_obj.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{label} exceeds {limit_mb} MB size limit.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def read_upload_with_limit(
    upload: UploadFile,
    max_mb: int,
    label: str = "File",
) -> bytes:
    """Read an async FastAPI UploadFile enforcing a byte limit matching frontend rules."""
    limit_mb = max(1, int(max_mb))
    max_bytes = limit_mb * 1024 * 1024
    chunks = []
    total = 0
    while True:
        chunk = await upload.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{label} exceeds {limit_mb} MB size limit.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@lru_cache(maxsize=1)
def get_email_sender() -> MailProvider:
    """Return the configured MailProvider singleton (Resend SMTP by default)."""
    return ResendMailProvider()


@lru_cache(maxsize=1)
def get_template_parser() -> TemplateParser:
    """Return the template parser instance."""
    return TemplateParser()


@lru_cache(maxsize=1)
def get_mapping_suggester() -> MappingSuggester:
    """Return the mapping suggester loaded with marketplace knowledge packs."""
    return MappingSuggester(packs=[MyntraKnowledgePack(), AmazonKnowledgePack()])


@lru_cache(maxsize=1)
def get_mapping_engine() -> MappingEngine:
    """Return the configured MappingEngine with 1-to-1 Direct, UUID, and Constant strategies."""
    return MappingEngine(registry=create_default_registry(), writer=ExcelWriter())


@lru_cache(maxsize=1)
def get_image_service() -> SKUImageGenerationService:
    """Return the SKUImageGenerationService configured via Config / .env."""
    generator = NanoBananaAngleGenerator()
    host = (
        ImgBBImageHost()
        if config.imgbb_api_key
        else LocalDiskImageHost(config.output_dir / "generated_angles")
    )
    pipeline = ImageGenerationPipeline(
        generator=generator,
        host=host,
        timeout=config.imgbb_timeout,
    )
    return SKUImageGenerationService(pipeline=pipeline)


def create_access_token(
    subject: str,
    extra_claims: Optional[Dict[str, Any]] = None,
    expires_minutes: Optional[int] = None,
) -> str:
    """Issue a signed JWT access token using centralized Config settings."""
    if not config.jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT_SECRET is not configured",
        )

    expire_delta = timedelta(
        minutes=expires_minutes
        if expires_minutes is not None
        else config.jwt_expire_minutes
    )
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int((now + expire_delta).timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(
        payload,
        config.jwt_secret,
        algorithm=config.jwt_algorithm,
    )


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    cookie_token: Optional[str] = Cookie(default=None, alias=AUTH_COOKIE_NAME),
    db: DatabaseInterface = Depends(get_db_service),
) -> UserRecord:
    """Decode Bearer JWT or HttpOnly session cookie and return the active UserRecord."""
    if not config.jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT_SECRET is not configured",
        )

    token = credentials.credentials if credentials and credentials.credentials else cookie_token
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    try:
        payload = jwt.decode(
            token,
            config.jwt_secret,
            algorithms=[config.jwt_algorithm],
        )
        sub = payload.get("sub")
        if sub is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication credentials",
            )
        user_id = int(sub)
    except (JWTError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
        ) from exc

    user = db.get_user_by_id(user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )
    return user
