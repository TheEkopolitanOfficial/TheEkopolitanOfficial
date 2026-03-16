"""
SEER API — Telemetry (Observation) Data Models
Defines the canonical shape of every inference event ingested by /observe.
Raw prompt and completion content is never stored unless the account has
explicitly opted in — only SHA-256 hashes are persisted by default.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


# ─── Enumerations ─────────────────────────────────────────────────────────────

class ModelProvider(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    MISTRAL = "mistral"
    COHERE = "cohere"
    GOOGLE = "google"
    META = "meta"
    GROQ = "groq"
    TOGETHER = "together"
    AZURE_OPENAI = "azure_openai"
    BEDROCK = "bedrock"
    CUSTOM = "custom"


class ObservationStatus(StrEnum):
    SUCCESS = "success"
    ERROR = "error"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    CONTENT_FILTERED = "content_filtered"


class HardwareType(StrEnum):
    GPU_CLOUD = "gpu_cloud"
    GPU_ON_PREM = "gpu_on_prem"
    CPU = "cpu"
    NPU = "npu"
    EDGE_ARM = "edge_arm"
    EDGE_RISCV = "edge_riscv"
    EDGE_ESP32 = "edge_esp32"
    MOBILE = "mobile"
    UNKNOWN = "unknown"


class TaskType(StrEnum):
    COMPLETION = "completion"
    CHAT = "chat"
    EMBEDDINGS = "embeddings"
    CODE = "code"
    SUMMARISATION = "summarisation"
    CLASSIFICATION = "classification"
    QA = "qa"
    AGENT_STEP = "agent_step"
    TOOL_CALL = "tool_call"
    CUSTOM = "custom"


# ─── Sub-models ───────────────────────────────────────────────────────────────

class ToolCall(BaseModel):
    """Represents a single tool/function call made within an agentic step."""
    tool_id: str = Field(..., description="Unique ID of this tool invocation")
    tool_name: str = Field(..., max_length=128)
    latency_ms: float = Field(..., ge=0)
    success: bool
    error: str | None = None
    # Input/output are hashed — never stored raw
    input_hash: str | None = Field(None, description="SHA-256 of tool input JSON")
    output_hash: str | None = Field(None, description="SHA-256 of tool output JSON")


class HardwareContext(BaseModel):
    """Optional hardware telemetry — populated by Kàkàņfò edge agents."""
    hardware_id: str = Field(..., max_length=128, description="Unique identifier for the hardware node")
    hardware_type: HardwareType = HardwareType.UNKNOWN
    model_name: str | None = Field(None, max_length=128, description="e.g. ARM Cortex-A53, NVIDIA A100")
    # Performance
    gpu_utilisation_pct: float | None = Field(None, ge=0, le=100)
    memory_used_mb: float | None = Field(None, ge=0)
    memory_total_mb: float | None = Field(None, ge=0)
    power_draw_watts: float | None = Field(None, ge=0)
    temperature_celsius: float | None = None
    # Quantisation
    quantisation: str | None = Field(None, description="e.g. INT8, INT4, FP16, FP32")
    tokens_per_second: float | None = Field(None, ge=0)


# ─── Core Request / Response ──────────────────────────────────────────────────

class ObservationCreate(BaseModel):
    """
    The payload sent to POST /v1/observe.
    The SDK wraps a model call and populates this automatically.
    """
    # ── Identity (set by SDK; validated server-side) ─────────────────────
    client_request_id: str | None = Field(
        default=None,
        max_length=128,
        description="Optional client-side idempotency key. SEER deduplicates on this.",
    )

    # ── Model metadata ───────────────────────────────────────────────────
    model_provider: ModelProvider
    model_id: str = Field(..., max_length=128, description="e.g. gpt-4o, claude-3-5-sonnet-20241022")
    task_type: TaskType = TaskType.CHAT

    # ── Token counts ─────────────────────────────────────────────────────
    prompt_tokens: int = Field(..., ge=0)
    completion_tokens: int = Field(..., ge=0)
    total_tokens: int = Field(..., ge=0)

    # ── Content hashes (never store raw content by default) ──────────────
    prompt_hash: str | None = Field(
        None,
        description="Client-computed SHA-256 hex of the prompt string. Used for regression detection.",
    )

    # ── Performance ──────────────────────────────────────────────────────
    latency_ms: float = Field(..., ge=0, description="End-to-end wall-clock latency in milliseconds")
    time_to_first_token_ms: float | None = Field(None, ge=0)

    # ── Cost ─────────────────────────────────────────────────────────────
    estimated_cost_usd: float | None = Field(None, ge=0)

    # ── Status / errors ───────────────────────────────────────────────────
    status: ObservationStatus = ObservationStatus.SUCCESS
    http_status_code: int | None = Field(None, ge=100, le=599)
    error_code: str | None = Field(None, max_length=64)
    error_message: str | None = Field(None, max_length=512)

    # ── Agentic context ───────────────────────────────────────────────────
    agent_id: str | None = Field(None, max_length=128, description="Stable identifier for the agent")
    chain_id: str | None = Field(
        None,
        max_length=128,
        description="Groups all steps in a single agentic execution chain",
    )
    chain_step: int | None = Field(None, ge=0, description="Step index within the chain (0-based)")
    tool_calls: list[ToolCall] | None = None

    # ── Hardware context (Kàkàņfò integration) ───────────────────────────
    hardware: HardwareContext | None = None

    # ── Routing / environment ─────────────────────────────────────────────
    environment: str = Field("production", max_length=32)
    region: str | None = Field(None, max_length=64, description="e.g. us-east-1, eu-west-2, ng-lagos-1")

    # ── Arbitrary tags for filtering ──────────────────────────────────────
    tags: dict[str, str] | None = Field(
        default=None,
        description="Up to 20 key-value pairs for filtering/grouping (keys and values max 64 chars each)",
    )

    # ── Optional raw content (only accepted when account has opted in) ────
    prompt: str | None = Field(None, description="Raw prompt — only stored if account.store_content=true")
    completion: str | None = Field(None, description="Raw completion — only stored if account.store_content=true")

    # ── Validators ────────────────────────────────────────────────────────
    @field_validator("tags")
    @classmethod
    def validate_tags(cls, v: dict[str, str] | None) -> dict[str, str] | None:
        if v is None:
            return v
        if len(v) > 20:
            raise ValueError("tags must contain no more than 20 key-value pairs")
        for key, value in v.items():
            if len(key) > 64 or len(value) > 64:
                raise ValueError("tag keys and values must not exceed 64 characters")
        return v

    @model_validator(mode="after")
    def validate_token_counts(self) -> "ObservationCreate":
        if self.prompt_tokens + self.completion_tokens > self.total_tokens:
            raise ValueError("total_tokens must be >= prompt_tokens + completion_tokens")
        return self

    @model_validator(mode="after")
    def auto_hash_prompt(self) -> "ObservationCreate":
        """Auto-compute prompt hash if raw prompt provided but hash not supplied."""
        if self.prompt and not self.prompt_hash:
            self.prompt_hash = hashlib.sha256(self.prompt.encode()).hexdigest()
        return self


class ObservationRecord(ObservationCreate):
    """
    Full observation record as stored and returned from the database.
    Extends ObservationCreate with server-assigned fields.
    """
    id: UUID = Field(default_factory=uuid4)
    account_id: UUID
    created_at: datetime = Field(default_factory=datetime.utcnow)

    # Computed by the scoring service
    quality_score: float | None = Field(None, ge=0, le=100)
    anomaly_detected: bool = False
    anomaly_signals: list[str] | None = None
