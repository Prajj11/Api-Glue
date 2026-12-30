"""Minimal public signed receiver for an exported API-Glue project."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from api_glue.config import Settings, get_settings
from api_glue.core.ingest import ingest_github_delivery
from api_glue.export_plan import ensure_exported_integration
from api_glue.storage.db import init_db


def create_receiver(settings: Settings | None = None) -> FastAPI:
    """Create a receiver-only app (no operator console, no control routes)."""
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        del application
        init_db(resolved.database_path)
        ensure_exported_integration(resolved, activate=True)
        yield

    app = FastAPI(title="API-Glue exported receiver", version="0.1.0", docs_url=None, redoc_url=None)
    app.state.settings = resolved

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "api-glue-receiver", "mode": resolved.app_mode.value}

    @app.post("/hooks/github")
    async def github_hook(request: Request) -> JSONResponse:
        raw_body = await request.body()
        status_code, payload = await asyncio.to_thread(
            ingest_github_delivery,
            resolved.database_path,
            resolved,
            raw_body=raw_body,
            headers=dict(request.headers),
        )
        return JSONResponse(status_code=status_code, content=payload)

    return app


app = create_receiver()
