"""Homelab Hub: aplicación FastAPI (un router por módulo, SPA estática)."""
from __future__ import annotations

import importlib
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .security import GuardMiddleware

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
SPA_ROUTES = ("/", "/pdf", "/ytmp3", "/calendar", "/calisthenics", "/expenses", "/ops", "/sqlviz", "/bgremove", "/settings", "/inbox", "/fcb", "/meteo", "/radar", "/eventos", "/design")

ROUTERS = ("pdf", "ytmp3", "calendar", "webhooks", "calisthenics", "expenses", "ops", "logs", "sqlviz", "bgremove", "settings", "inbox", "fcb", "meteo", "radar", "eventos")   # se amplía módulo a módulo

_stop = threading.Event()


def _housekeeping() -> None:
    """Tareas periódicas: limpieza de temporales de ytmp3 y suscripciones vencidas."""
    from .services import housekeeping

    while not _stop.wait(60):
        try:
            housekeeping.run_once()
        except Exception:  # pragma: no cover - no debe matar el hilo
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = db.connect()
    try:
        db.migrate(conn)
    finally:
        conn.close()
    from .services import housekeeping

    housekeeping.start_workers()
    housekeeping.run_once()
    from .services import scheduler

    scheduler.start()
    t = threading.Thread(target=_housekeeping, name="housekeeping", daemon=True)
    _stop.clear()
    t.start()
    yield
    _stop.set()
    scheduler.stop()
    housekeeping.stop_workers()


def create_app() -> FastAPI:
    app = FastAPI(title="Homelab Hub", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(GuardMiddleware)

    from .routers import health

    app.include_router(health.router)
    for name in ROUTERS:
        app.include_router(importlib.import_module(f"{__package__}.routers.{name}").router)

    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")

    def _index():
        return FileResponse(WEB_DIR / "index.html", media_type="text/html")

    for route in SPA_ROUTES:
        app.add_api_route(route, _index, methods=["GET"], include_in_schema=False)

    @app.exception_handler(404)
    async def _not_found(request, exc):
        return JSONResponse({"detail": "no encontrado"}, status_code=404)

    return app


app = create_app()
