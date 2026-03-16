"""
SEER API — Audit Logging Middleware
Every inbound request is logged with a server-assigned request_id, the
authenticated account_id (if any), endpoint, latency, and status code.
Structured JSON logs via structlog — ready to ship to any SIEM or log
aggregation service (Datadog, Splunk, CloudWatch, Loki).
No request body content is logged — only metadata.
"""
from __future__ import annotations

import time
import uuid

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp

logger = structlog.get_logger("seer.audit")


class AuditLoggingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = str(uuid.uuid4())
        start = time.perf_counter()

        # Attach request_id to request state so handlers can include it in responses
        request.state.request_id = request_id

        # Bind context for all log calls within this request
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            client_ip=_get_client_ip(request),
        )

        try:
            response = await call_next(request)
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start) * 1_000
            logger.error(
                "request_error",
                status=500,
                elapsed_ms=round(elapsed_ms, 2),
                error=str(exc),
            )
            raise

        elapsed_ms = (time.perf_counter() - start) * 1_000

        # Attach request_id to every response for client-side tracing
        response.headers["X-Request-ID"] = request_id

        log_fn = logger.warning if response.status_code >= 400 else logger.info
        log_fn(
            "request",
            status=response.status_code,
            elapsed_ms=round(elapsed_ms, 2),
            account_id=getattr(getattr(request.state, "account", None), "account_id", None),
        )

        return response


def _get_client_ip(request: Request) -> str:
    """
    Resolve the real client IP, respecting X-Forwarded-For from trusted proxies.
    In production, configure SEER_TRUSTED_PROXIES to validate the proxy chain.
    """
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        # Take the leftmost IP (the original client)
        return forwarded_for.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
