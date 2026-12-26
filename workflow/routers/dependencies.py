"""Shared FastAPI dependencies, JWT helpers, and lazy runtime service wiring."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException, status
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
from workflow.suggester import (
    AmazonKnowledgePack,
    MappingSuggester,
    MyntraKnowledgePack,
)
from workflow.templates import ExcelWriter, TemplateParser
from workflow.transforms import (
    CoalesceTransform,
    ConcatTransform,
    ConstantTransform,
    DirectTransform,
    FormulaTransform,
    GroupSequenceTransform,
    LookupTransform,
    TransformRegistry,
)
from workflow.schemas import TransformType, UserRecord

security = HTTPBearer()


@lru_cache(maxsize=1)
def get_db_service() -> DatabaseInterface:
    """Return the configured PostgresDatabase singleton (overrideable in tests)."""
    return PostgresDatabase()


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
    """Return the configured MappingEngine with registered transform strategies."""
    registry = TransformRegistry()
    registry.register(TransformType.DIRECT, DirectTransform())
    registry.register(TransformType.COALESCE, CoalesceTransform())
    registry.register(TransformType.CONCAT, ConcatTransform())
    registry.register(TransformType.GROUP_SEQUENCE, GroupSequenceTransform())
    registry.register(TransformType.FORMULA, FormulaTransform())
    registry.register(TransformType.LOOKUP, LookupTransform())
    registry.register(TransformType.CONSTANT, ConstantTransform())
    return MappingEngine(registry=registry, writer=ExcelWriter())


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
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: DatabaseInterface = Depends(get_db_service),
) -> UserRecord:
    """Decode Bearer JWT and return the active UserRecord from the database."""
    if not config.jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT_SECRET is not configured",
        )

    token = credentials.credentials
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
