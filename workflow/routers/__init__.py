"""FastAPI routers package for Excel-Matcher."""

from workflow.routers.auth import router as auth_router
from workflow.routers.dependencies import (
    create_access_token,
    get_current_user,
    get_db_service,
    get_image_service,
    get_mapping_engine,
    get_mapping_suggester,
    get_template_parser,
)
from workflow.routers.image_generation import router as image_generation_router
from workflow.routers.marketplace import router as marketplace_router
from workflow.routers.matching import router as matching_router

__all__ = [
    "auth_router",
    "matching_router",
    "image_generation_router",
    "marketplace_router",
    "create_access_token",
    "get_current_user",
    "get_db_service",
    "get_image_service",
    "get_mapping_engine",
    "get_mapping_suggester",
    "get_template_parser",
]
