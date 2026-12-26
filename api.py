"""Main FastAPI application entry point connecting all workflow routers."""

from contextlib import asynccontextmanager
from fastapi import FastAPI

from config import config
from workflow.routers import (
    auth_router,
    get_db_service,
    image_generation_router,
    marketplace_router,
    matching_router,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize storage directories and PostgreSQL schema on startup."""
    config.upload_dir.mkdir(parents=True, exist_ok=True)
    config.output_dir.mkdir(parents=True, exist_ok=True)

    if config.credentials_encryption_key and config.resolved_database_url:
        db = get_db_service()
        db.init_schema()

    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application with all modular routers."""
    application = FastAPI(title="Excel Matcher API", lifespan=lifespan)

    @application.get("/health", tags=["Health"])
    def health_check():
        return {"status": "ok", "env": config.app_env}

    application.include_router(auth_router)
    application.include_router(matching_router)
    application.include_router(image_generation_router)
    application.include_router(marketplace_router)
    return application


app = create_app()
