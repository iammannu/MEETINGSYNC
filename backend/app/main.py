"""FastAPI application entry point."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api.routes import router
from app.config import Settings, load_settings
from app.services.meeting_service import MeetingService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, service: MeetingService | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Reconcile once at startup. The data is static, so every request reads the same in-memory result.
        app.state.meeting_service = service or MeetingService.from_settings(settings)
        yield

    app = FastAPI(
        title="MeetingSync API",
        version="1.0.0",
        description="Reconciles CRM and calendar meeting records into unified meetings with field-level provenance.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET"], allow_headers=["*"]
    )
    app.include_router(router)
    _serve_frontend(app, settings.frontend_dist)
    return app


def _serve_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built single-page app from the same origin as the API.

    Real files (JS, CSS, favicon) are returned as-is. Any other non-API path returns index.html so client-side
    navigation works. Unknown /api paths keep their JSON 404.
    """
    index = dist / "index.html"
    if not index.is_file():
        logger.warning("Frontend build not found at %s; serving the API only.", dist)
        return
    root = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (root / path).resolve()
        # is_relative_to blocks path traversal outside the build directory.
        if path and candidate.is_relative_to(root) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)


app = create_app()
