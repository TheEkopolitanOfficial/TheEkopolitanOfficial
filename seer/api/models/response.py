"""
SEER API — Standard Response Envelopes
Every API response is wrapped in a consistent envelope so SDKs and clients
can always rely on the same top-level shape, regardless of endpoint.
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, Field

T = TypeVar("T")


class SeerStatus(StrEnum):
    HEALTHY  = "healthy"   # All signals nominal
    DEGRADED = "degraded"  # One or more checks in warning band
    ANOMALY  = "anomaly"   # Anomaly detected, prescription available
    ERROR    = "error"     # Processing error (check signals for detail)


class ApiResponse(BaseModel, Generic[T]):
    """
    Standard success envelope.
    All 2xx responses from SEER use this shape:
        { "ok": true, "data": <T>, "meta": { ... } }
    """
    ok: bool = True
    data: T
    meta: ResponseMeta


class ErrorDetail(BaseModel):
    code: str = Field(..., description="Machine-readable error code, e.g. RATE_LIMIT_EXCEEDED")
    message: str = Field(..., description="Human-readable error description")
    field: str | None = Field(None, description="For validation errors — the offending field path")
    docs_url: str | None = Field(None, description="Link to relevant documentation")


class ErrorResponse(BaseModel):
    """
    Standard error envelope.
    All 4xx/5xx responses from SEER use this shape:
        { "ok": false, "error": { ... }, "meta": { ... } }
    """
    ok: bool = False
    error: ErrorDetail
    meta: "ResponseMeta"


class ResponseMeta(BaseModel):
    """Metadata included on every response — useful for debugging and support."""
    request_id: UUID = Field(..., description="Server-assigned unique request ID for tracing")
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    version: str = Field("v1", description="API version that served this request")
    processing_ms: float | None = Field(None, description="Server-side processing time in milliseconds")


class SeerSignal(BaseModel):
    """
    A single named signal surfaced by SEER.
    Signals are the raw observations; prescriptions are derived from them.
    """
    name: str = Field(..., max_length=64)
    value: Any
    unit: str | None = Field(None, max_length=32, description="e.g. ms, tokens, percent")
    status: SeerStatus
    detail: str | None = Field(None, max_length=256)


class SeerObserveResponse(BaseModel):
    """Response body for POST /v1/observe."""
    observation_id: UUID
    status: SeerStatus
    quality_score: float | None = Field(None, ge=0, le=100)
    anomaly_detected: bool
    anomaly_signals: list[str] | None = None
    prescription: str | None = Field(
        None,
        description="Top-priority actionable recommendation when anomaly detected",
    )
    signals: list[SeerSignal]


class SeerEvaluateResponse(BaseModel):
    """Response body for POST /v1/evaluate (wraps EvaluationResult)."""
    evaluation_id: UUID
    status: SeerStatus
    overall_score: float = Field(..., ge=0, le=100)
    overall_status: str
    passed: int
    failed: int
    warnings: int
    results: list[dict[str, Any]]
    prescriptions: list[dict[str, Any]]
    processing_ms: float


class HealthResponse(BaseModel):
    """Response body for GET /health."""
    status: str = "ok"
    version: str
    environment: str
    uptime_seconds: float
    checks: dict[str, str] = Field(
        description="Component health checks: database, redis, etc.",
    )
