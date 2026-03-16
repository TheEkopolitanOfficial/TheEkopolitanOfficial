"""
SEER API — Application Entry Point
Wires all routers, middleware, and lifecycle hooks together.
"""
from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Any

import redis.asyncio as aioredis
import structlog
import structlog.contextvars
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.config import get_settings
from api.middleware import AuditLoggingMiddleware, SecurityHeadersMiddleware
from api.models.response import ErrorDetail, ErrorResponse, HealthResponse, ResponseMeta
from api.routers import evaluate_router, observe_router
from api.security.rate_limiter import RateLimiter

settings = get_settings()
logger = structlog.get_logger("seer.main")
_START_TIME = time.time()


# ─── Startup / shutdown ────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialise shared resources on startup, tear down on shutdown."""
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            __import__("logging").getLevelName(settings.log_level)
        ),
    )

    logger.info("seer_starting", env=settings.env, version=settings.api_version)

    # Redis connection pool
    redis_client = aioredis.from_url(
        settings.redis_url,
        max_connections=settings.redis_max_connections,
        decode_responses=True,
    )
    app.state.redis = redis_client
    app.state.rate_limiter = RateLimiter(redis_client)

    # Database session factory (optional — skipped if URL is the default)
    app.state.session_factory = None
    if "localhost" not in settings.database_url or not settings.is_development:
        try:
            from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
            engine = create_async_engine(
                settings.database_url,
                pool_size=settings.database_pool_size,
                max_overflow=settings.database_max_overflow,
                pool_timeout=settings.database_pool_timeout,
                pool_pre_ping=True,
            )
            app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
            logger.info("db_connected")
        except Exception as exc:
            logger.warning("db_connection_skipped", reason=str(exc))

    logger.info("seer_ready", port=settings.port)
    yield

    # Graceful shutdown
    await redis_client.aclose()
    logger.info("seer_shutdown")


# ─── Application factory ──────────────────────────────────────────────────────

def create_app() -> FastAPI:
    app = FastAPI(
        title="SEER API",
        description=(
            "SEER — AI Observability, Evaluation and Prescriptive Intelligence.\n\n"
            "A single API that observes, evaluates, and prescribes across every layer "
            "an AI system touches — from the model call to the network packet to the "
            "hardware chip.\n\n"
            "**Authentication:** provide your API key in the `X-SEER-API-Key` header."
        ),
        version=settings.api_version,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
        openapi_url="/openapi.json" if not settings.is_production else None,
        lifespan=lifespan,
    )

    # ── Middleware (order matters — outermost applied first) ───────────────
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(AuditLoggingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=[
            "X-Request-ID",
            "X-RateLimit-Limit-Minute",
            "X-RateLimit-Remaining-Minute",
            "X-RateLimit-Limit-Day",
            "X-RateLimit-Remaining-Day",
        ],
    )

    # ── Routers ────────────────────────────────────────────────────────────
    prefix = f"/{settings.api_version}"
    app.include_router(observe_router,  prefix=prefix)
    app.include_router(evaluate_router, prefix=prefix)

    # ── Exception handlers ─────────────────────────────────────────────────
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        first_error = exc.errors()[0] if exc.errors() else {}
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=ErrorResponse(
                error=ErrorDetail(
                    code="VALIDATION_ERROR",
                    message=first_error.get("msg", "Validation failed"),
                    field=" → ".join(str(loc) for loc in first_error.get("loc", [])),
                    docs_url="https://seerlabs.xyz/docs/errors#validation",
                ),
                meta=ResponseMeta(request_id=__import__("uuid").uuid4()),
            ).model_dump(mode="json"),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("unhandled_error", path=request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=ErrorResponse(
                error=ErrorDetail(
                    code="INTERNAL_ERROR",
                    message="An unexpected error occurred. The SEER team has been notified.",
                ),
                meta=ResponseMeta(request_id=__import__("uuid").uuid4()),
            ).model_dump(mode="json"),
        )

    # ── Utility endpoints ──────────────────────────────────────────────────
    @app.get("/health", response_model=HealthResponse, tags=["System"])
    async def health(request: Request) -> HealthResponse:
        checks: dict[str, str] = {}
        try:
            await request.app.state.redis.ping()
            checks["redis"] = "ok"
        except Exception:
            checks["redis"] = "error"
        checks["database"] = "ok" if request.app.state.session_factory else "skipped"
        return HealthResponse(
            version=settings.api_version,
            environment=settings.env,
            uptime_seconds=round(time.time() - _START_TIME, 2),
            checks=checks,
        )

    @app.get("/", tags=["System"])
    async def root() -> dict[str, Any]:
        return {
            "service": "SEER API",
            "version": settings.api_version,
            "docs": "/docs" if not settings.is_production else "https://seerlabs.xyz/docs",
            "health": "/health",
        }

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "api.main:app",
        host=settings.host,
        port=settings.port,
        workers=settings.workers,
        log_config=None,  # structlog handles logging
        access_log=False,
    )
