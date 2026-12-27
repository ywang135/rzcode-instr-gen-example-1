"""云端 FastAPI 应用入口。"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.config import (
    FEATURE_AUTO_DISPATCH,
    FEATURE_CLOUD_SYNC,
    Settings,
    load_settings,
)
from backend.database import make_engine, make_session_factory
from backend.routers.audit import router as audit_router
from backend.routers.auth import router as auth_router
from backend.routers.capacity import router as capacity_router
from backend.routers.requests import router as requests_router
from backend.routers.telemetry import router as telemetry_router

FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings if settings is not None else load_settings()
    logging.basicConfig(level=getattr(logging, cfg.log_level, logging.INFO))
    app = FastAPI(title="衡电社区充电桩有序充电控制软件", version="1.0.0")
    app.state.settings = cfg
    app.state.engine = make_engine(cfg.database_url)
    app.state.session_factory = make_session_factory(app.state.engine)
    app.include_router(audit_router)
    app.include_router(auth_router)
    app.include_router(capacity_router)
    app.include_router(requests_router)
    app.include_router(telemetry_router)

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/features", tags=["health"])
    def features() -> dict[str, bool]:
        return {"auto_dispatch": FEATURE_AUTO_DISPATCH, "cloud_sync": FEATURE_CLOUD_SYNC}

    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    return app


app = create_app()
