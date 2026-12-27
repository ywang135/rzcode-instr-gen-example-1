"""云端 FastAPI 应用入口。"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.config import Settings, load_settings
from backend.database import make_engine, make_session_factory
from backend.routers.auth import router as auth_router

FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings if settings is not None else load_settings()
    logging.basicConfig(level=getattr(logging, cfg.log_level, logging.INFO))
    app = FastAPI(title="衡电社区充电桩有序充电控制软件", version="1.0.0")
    app.state.settings = cfg
    app.state.engine = make_engine(cfg.database_url)
    app.state.session_factory = make_session_factory(app.state.engine)
    app.include_router(auth_router)
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "index.html")

    return app


app = create_app()
