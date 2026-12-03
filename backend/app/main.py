"""FastAPI application entrypoint.

Run from backend/:  uvicorn app.main:app --reload
Database schema is managed by Alembic (`alembic upgrade head`), not create_all().
"""

import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import analyses, auth, dashboard, files, patients, reports, risk, stage, users
from app.core.config import settings
from app.core.errors import register_error_handlers
from app.core.ratelimit import limiter
from app.database import engine
from app.services import model_service, storage

logging.basicConfig(level=settings.LOG_LEVEL, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("nextcervical")

API_PREFIX = "/api"


def _warm_model() -> None:
    try:
        model_service.get_engine()
        logger.info("Model loaded and ready")
    except Exception:  # surfaced again, with details, when an analysis is run
        logger.exception("Model warm-up failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    storage.upload_root()  # create upload dir at startup, not at import time
    status = model_service.model_status()
    if status["available"]:
        logger.info("Model found at %s; loading in the background", status["path"])
        # Warm the model so the first analysis doesn't pay the PyTorch start-up cost.
        threading.Thread(target=_warm_model, daemon=True).start()
    else:
        logger.warning("Model unavailable: %s. Analyses cannot run until a trained model is added.",
                       status["reason"])
    yield


app = FastAPI(
    title=settings.APP_NAME,
    description="AI-assisted cervical cytology screening support. Not a diagnostic device.",
    version="0.2.0",
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)
app.state.limiter = limiter
register_error_handlers(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,  # needed for the httpOnly refresh-token cookie
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if settings.is_production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


for module in (auth, users, patients, analyses, files, dashboard, reports, risk, stage):
    app.include_router(module.router, prefix=API_PREFIX)


def _mount_frontend(dist: Path) -> None:
    """Serve the built single-page app: real files as-is, every other non-API path -> index.html."""
    index = dist / "index.html"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith(("api/", "docs", "redoc", "openapi.json")):
            raise StarletteHTTPException(status_code=404, detail="Not found")
        candidate = (dist / full_path).resolve()
        if full_path and dist.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


@app.get("/health", tags=["system"])
def health():
    """Liveness: the process is up."""
    return {"status": "ok", "version": app.version, "environment": settings.ENV}


@app.get("/ready", tags=["system"])
def ready():
    """Readiness: database reachable; reports whether the model is loaded."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:  # pragma: no cover
        logger.exception("Database readiness check failed")
        db_ok = False
    model = model_service.model_status()
    body = {"database": "ok" if db_ok else "unavailable", "model": "loaded" if model["available"] else "missing"}
    if not db_ok:
        return JSONResponse(status_code=503, content=body)
    return body


# Registered last so /api, /health, /ready and /docs keep priority over the SPA catch-all.
if settings.FRONTEND_DIST and (Path(settings.FRONTEND_DIST) / "index.html").is_file():
    _mount_frontend(Path(settings.FRONTEND_DIST))
