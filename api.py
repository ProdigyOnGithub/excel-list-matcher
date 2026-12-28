"""Main FastAPI application entry point connecting API routers and the Catazo web frontend."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from config import BASE_DIR, config
from workflow.routers import (
    auth_router,
    get_db_service,
    get_workspace_service,
    image_generation_router,
    marketplace_router,
    matching_router,
    workspace_router,
)

FRONTEND_PUBLIC_DIR = BASE_DIR / "frontend" / "public"


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize storage directories and PostgreSQL schema on startup."""
    config.upload_dir.mkdir(parents=True, exist_ok=True)
    config.output_dir.mkdir(parents=True, exist_ok=True)

    if config.credentials_encryption_key and config.resolved_database_url:
        db = get_db_service()
        db.init_schema()
        ws = get_workspace_service()
        ws.init_schema()

    yield


def create_app(frontend_dir: Path = FRONTEND_PUBLIC_DIR) -> FastAPI:
    """Create and configure the FastAPI application with all API routers and static UI."""
    application = FastAPI(title="Excel Matcher API", lifespan=lifespan)

    @application.get("/health", tags=["Health"])
    def health_check():
        return {"status": "ok", "env": config.app_env}

    application.include_router(auth_router)
    application.include_router(matching_router)
    application.include_router(image_generation_router)
    application.include_router(marketplace_router)
    application.include_router(workspace_router)

    if frontend_dir.is_dir():
        login_html = frontend_dir / "login.html"
        index_html = frontend_dir / "index.html"
        handoff_html = frontend_dir / "handoff" / "index.html"

        if login_html.is_file():
            @application.get("/login", include_in_schema=False)
            def serve_login():
                return FileResponse(login_html)

        if handoff_html.is_file():
            @application.get("/handoff", include_in_schema=False)
            def serve_handoff():
                return FileResponse(handoff_html)

        if index_html.is_file():
            @application.get("/", include_in_schema=False)
            def serve_root():
                return FileResponse(index_html)

        application.mount(
            "/",
            StaticFiles(directory=str(frontend_dir), html=True),
            name="frontend",
        )

    return application


app = create_app()
