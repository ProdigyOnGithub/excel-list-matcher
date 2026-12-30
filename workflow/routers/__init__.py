"""FastAPI routers package for Excel-Matcher."""

from workflow.mail import MailProvider, ResendMailProvider
from workflow.routers.auth import router as auth_router
from workflow.routers.dependencies import (
    AUTH_COOKIE_NAME,
    create_access_token,
    get_current_user,
    get_db_service,
    get_email_sender,
    get_image_service,
    get_mapping_engine,
    get_mapping_suggester,
    get_optional_workspace_id,
    get_template_parser,
    raise_workspace_http_error,
)
from workflow.routers.image_generation import router as image_generation_router
from workflow.routers.marketplace import router as marketplace_router
from workflow.routers.matching import router as matching_router

__all__ = [
    "AUTH_COOKIE_NAME",
    "MailProvider",
    "ResendMailProvider",
    "auth_router",
    "matching_router",
    "image_generation_router",
    "marketplace_router",
    "create_access_token",
    "get_current_user",
    "get_db_service",
    "get_email_sender",
    "get_optional_workspace_id",
    "raise_workspace_http_error",
    "get_image_service",
    "get_mapping_engine",
    "get_mapping_suggester",
    "get_template_parser",
]
