"""SEER Python SDK — Type definitions."""
from __future__ import annotations

from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class EvalCheck(StrEnum):
    QUALITY          = "quality"
    RELEVANCE        = "relevance"
    COHERENCE        = "coherence"
    FACTUALITY       = "factuality"
    HALLUCINATION    = "hallucination"
    TOXICITY         = "toxicity"
    PROMPT_INJECTION = "prompt_injection"
    PII_LEAKAGE      = "pii_leakage"
    CONCISENESS      = "conciseness"
    CODE_SAFETY      = "code_safety"
    CONTEXT_DRIFT    = "context_drift"
    REGRESSION       = "regression"


class SeerError(Exception):
    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(f"[{code}] {message}")


class ObservationRequest(BaseModel):
    client_request_id: str | None = None
    model_provider: str
    model_id: str
    task_type: str = "chat"
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    prompt_hash: str | None = None
    latency_ms: float
    time_to_first_token_ms: float | None = None
    estimated_cost_usd: float | None = None
    status: str = "success"
    error_code: str | None = None
    agent_id: str | None = None
    chain_id: str | None = None
    chain_step: int | None = None
    environment: str = "production"
    tags: dict[str, str] | None = None


class ObservationResponse(BaseModel):
    observation_id: UUID
    status: str
    quality_score: float | None = None
    anomaly_detected: bool = False
    anomaly_signals: list[str] | None = None
    prescription: str | None = None
    signals: list[dict[str, Any]] = []

    @property
    def is_healthy(self) -> bool:
        return self.status == "healthy"

    @property
    def is_anomaly(self) -> bool:
        return self.anomaly_detected


class EvaluationRequest(BaseModel):
    prompt: str
    completion: str
    checks: list[str] = ["quality", "relevance", "hallucination"]
    thresholds: dict[str, float] | None = None
    reference_output: str | None = None
    model_provider: str | None = None
    model_id: str | None = None
    observation_id: str | None = None


class EvaluationResponse(BaseModel):
    evaluation_id: UUID
    status: str
    overall_score: float
    overall_status: str
    passed: int
    failed: int
    warnings: int
    results: list[dict[str, Any]] = []
    prescriptions: list[dict[str, Any]] = []
    processing_ms: float

    @property
    def passed_all(self) -> bool:
        return self.overall_status == "passed"

    @property
    def top_prescription(self) -> str | None:
        if not self.prescriptions:
            return None
        by_priority = sorted(self.prescriptions, key=lambda p: p.get("priority", 99))
        return by_priority[0].get("detail") if by_priority else None
