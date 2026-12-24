"""
ACMEBANK Incentive KPI Dashboard — FastAPI backend (Phase 1).

Read-only display API backed by the live MSSQL KPI view.
"""
from __future__ import annotations

import contextlib
import logging
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .auth import config as auth_config
from .data import db
from .logging_config import setup_logging
from .routers import auth, kpi, structure

# Max concurrent sync-endpoint requests. AnyIO defaults to 40; raised for the
# spike after the daily data refresh.
THREADPOOL_SIZE = int(os.environ.get("REQUEST_THREADPOOL_SIZE") or 80)

# Configure application logging (console-only) before anything else logs.
setup_logging()
logger = logging.getLogger(__name__)


@contextlib.asynccontextmanager
async def _lifespan(app: FastAPI):
    """Startup/shutdown hook. Uses the lifespan API, not the deprecated
    @app.on_event("startup") which is slated for removal."""
    origins = _allowed_origins()
    logger.info("API starting up. Allowed CORS origins: %s", origins)
    if not os.environ.get("CORS_ALLOWED_ORIGINS", "").strip():
        # Loud on the dev fallback: a deploy that forgets this silently runs
        # with localhost origins and is NOT enforcing the intended allow-list.
        logger.warning(
            "CORS_ALLOWED_ORIGINS is not set — falling back to local dev "
            "origins %s. In any deployed environment set it explicitly to the "
            "frontend's exact origin(s).",
            origins,
        )

    # Auth posture, logged so the running configuration is never ambiguous.
    if auth_config.AUTH_DEV_MINT_ENABLED:
        logger.warning(
            "AUTH_DEV_MINT_ENABLED=true: /dev/handoff/* can mint hand-off "
            "tokens for ANY employee code. Local development only."
        )
    if not auth_config.SESSION_SECRET:
        logger.warning(
            "SESSION_SECRET is not set - the identity hand-off and "
            "/api/kpi/me cannot issue or read a session until it is."
        )

    # Endpoints are sync (`def`) because pyodbc blocks, so FastAPI runs them in
    # AnyIO's threadpool — whose default 40 is the concurrency ceiling. Making
    # them `async def` would be worse: a blocking call on the event loop stalls
    # every other request. Keep above DB_POOL_MAX_SIZE; the pool is what bounds
    # pressure on SQL Server.
    try:
        import anyio.to_thread

        limiter = anyio.to_thread.current_default_thread_limiter()
        limiter.total_tokens = THREADPOOL_SIZE
        logger.info(
            "Request threadpool sized to %d; DB pool max %d per worker.",
            THREADPOOL_SIZE, db.POOL_MAX_SIZE,
        )
    except Exception:  # pragma: no cover - never block startup on tuning
        logger.warning("Could not resize the request threadpool", exc_info=True)

    yield

    # Close pooled connections so no sockets are left open on SQL Server.
    db.close_pool()


app = FastAPI(
    title="ACMEBANK Incentive KPI Dashboard API",
    description="Read-only KPI display API (Phase 1).",
    version="0.1.0",
    lifespan=_lifespan,
)


def _allowed_origins() -> list[str]:
    """Exact-origin allow-list from CORS_ALLOWED_ORIGINS (comma-separated).

    Never a wildcard — an operator must name each trusted origin. Falls back to
    the Vite dev origins when unset, harmless in prod. CORS is a browser-side
    control, not authentication.
    """
    raw = os.environ.get("CORS_ALLOWED_ORIGINS", "").strip()
    if raw:
        return [o.strip() for o in raw.split(",") if o.strip()]
    # Dev fallback: Vite dev server origins.
    return ["http://localhost:5173", "http://127.0.0.1:5173"]


def _cors_origins_explicit() -> bool:
    """True only when an operator has named the allowed origins."""
    return bool(os.environ.get("CORS_ALLOWED_ORIGINS", "").strip())


app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    # Cookies only when the allow-list was set explicitly: pairing them with
    # the localhost fallback would let a misconfigured deploy accept
    # credentials from an unintended origin.
    allow_credentials=_cors_origins_explicit(),
    # GET for reads; POST only for /auth/logout.
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(kpi.router)
app.include_router(structure.router)

# DEV-ONLY stand-in for the HRMS minter; delete once the real hand-off is live.
if auth_config.AUTH_DEV_MINT_ENABLED:  # pragma: no cover - dev only
    from .auth import dev_mint

    app.include_router(dev_mint.router)


@app.exception_handler(TimeoutError)
async def _pool_exhausted_handler(request: Request, exc: TimeoutError) -> JSONResponse:
    """Pool had nothing free within the acquire timeout — momentarily
    overloaded, not broken. 503 + Retry-After tells the caller and any load
    balancer to back off rather than reporting a generic failure."""
    logger.warning(
        "Database pool exhausted on %s %s: %s", request.method, request.url.path, exc
    )
    return JSONResponse(
        status_code=503,
        content={"detail": "Service is busy. Please try again in a moment."},
        headers={"Retry-After": "5"},
    )


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log any unhandled exception with a traceback and return a generic 500 —
    never leak the detail or stack. Deliberate HTTPExceptions are handled by
    FastAPI and do not reach here."""
    logger.error("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


@app.get("/health", tags=["meta"])
def health() -> dict:
    return {"status": "ok"}
