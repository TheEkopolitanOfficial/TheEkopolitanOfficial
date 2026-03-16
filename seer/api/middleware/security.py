"""
SEER API — Security Headers Middleware
Attaches OWASP-recommended security headers to every response.
Also enforces HTTPS in production and rejects oversized request bodies
before they reach any handler logic.
"""
from __future__ import annotations

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp

from api.config import get_settings

settings = get_settings()

# Maximum request body size: 10MB. Larger payloads are rejected immediately.
_MAX_BODY_SIZE = 10 * 1024 * 1024  # 10 MB


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # ── Content-length guard ──────────────────────────────────────────
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > _MAX_BODY_SIZE:
            return Response(
                content='{"ok":false,"error":{"code":"PAYLOAD_TOO_LARGE","message":"Request body exceeds 10MB limit"}}',
                status_code=413,
                media_type="application/json",
            )

        # ── HTTPS enforcement in production ───────────────────────────────
        if settings.is_production and request.url.scheme != "https":
            https_url = request.url.replace(scheme="https")
            return Response(
                status_code=301,
                headers={"Location": str(https_url)},
            )

        response = await call_next(request)

        # ── Security headers ──────────────────────────────────────────────
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=()"
        )

        csp_parts = [
            "default-src 'none'",
            "script-src 'none'",
            "style-src 'none'",
            "img-src 'none'",
            "connect-src 'none'",
            "frame-ancestors 'none'",
            "base-uri 'none'",
            "form-action 'none'",
        ]
        response.headers["Content-Security-Policy"] = "; ".join(csp_parts)

        if settings.is_production:
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains; preload"
            )

        # Remove headers that leak server information
        response.headers.pop("Server", None)
        response.headers.pop("X-Powered-By", None)

        return response


class CORSValidationMiddleware(BaseHTTPMiddleware):
    """
    Validates CORS preflight requests against the configured allowed origins.
    Rejects requests from disallowed origins with 403 in production.
    """
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        self._allowed = set(settings.cors_origins)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        origin = request.headers.get("origin")
        if origin and settings.is_production and origin not in self._allowed:
            return Response(
                content='{"ok":false,"error":{"code":"ORIGIN_FORBIDDEN","message":"Origin not permitted"}}',
                status_code=403,
                media_type="application/json",
            )
        return await call_next(request)
