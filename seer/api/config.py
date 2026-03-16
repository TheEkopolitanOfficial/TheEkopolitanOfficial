"""
SEER API — Configuration
Centralised settings loaded from environment variables via pydantic-settings.
All secrets are validated at startup — the app refuses to start if required
values are missing or insecure defaults are detected in production.
"""
from __future__ import annotations

import secrets
from enum import StrEnum
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class Tier(StrEnum):
    FREE = "free"
    GROWTH = "growth"
    SCALE = "scale"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SEER_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ────────────────────────────────────────────────────────
    env: Environment = Environment.DEVELOPMENT
    api_version: str = "v1"
    host: str = "0.0.0.0"
    port: int = 8000
    workers: int = 1
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # ── Security ──────────────────────────────────────────────────────────
    secret_key: str = secrets.token_hex(64)  # overridden by env var in prod
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 7
    api_key_header: str = "X-SEER-API-Key"
    api_key_min_length: int = 32
    webhook_signing_secret: str = secrets.token_hex(32)

    # ── Database ──────────────────────────────────────────────────────────
    database_url: str = "postgresql+asyncpg://seer:seer_pass@localhost:5432/seer"
    database_pool_size: int = 20
    database_max_overflow: int = 10
    database_pool_timeout: int = 30

    # ── Redis ─────────────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    redis_max_connections: int = 50

    # ── Rate Limits ───────────────────────────────────────────────────────
    rate_limit_free_rpm: int = 60
    rate_limit_free_rpd: int = 5_000
    rate_limit_growth_rpm: int = 500
    rate_limit_growth_rpd: int = 100_000
    rate_limit_scale_rpm: int = 5_000
    rate_limit_scale_rpd: int = 10_000_000

    # ── CORS ──────────────────────────────────────────────────────────────
    cors_origins: list[str] = ["http://localhost:3000"]

    # ── Storage ───────────────────────────────────────────────────────────
    store_content: bool = False  # never store raw prompts/completions by default

    # ── Anomaly Detection ─────────────────────────────────────────────────
    anomaly_window_minutes: int = 10
    anomaly_latency_multiplier: float = 3.0
    anomaly_score_drop_threshold: float = 15.0
    anomaly_error_rate_threshold: float = 0.05

    # ── Webhooks ──────────────────────────────────────────────────────────
    webhook_timeout_seconds: int = 10
    webhook_max_retries: int = 3
    webhook_retry_backoff_base: int = 2

    # ── Derived ───────────────────────────────────────────────────────────
    @property
    def is_production(self) -> bool:
        return self.env == Environment.PRODUCTION

    @property
    def is_development(self) -> bool:
        return self.env == Environment.DEVELOPMENT

    def rate_limits_for_tier(self, tier: Tier) -> dict[str, int]:
        return {
            Tier.FREE: {"rpm": self.rate_limit_free_rpm, "rpd": self.rate_limit_free_rpd},
            Tier.GROWTH: {"rpm": self.rate_limit_growth_rpm, "rpd": self.rate_limit_growth_rpd},
            Tier.SCALE: {"rpm": self.rate_limit_scale_rpm, "rpd": self.rate_limit_scale_rpd},
        }[tier]

    # ── Validators ────────────────────────────────────────────────────────
    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: str | list[str]) -> list[str]:
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",")]
        return v

    @model_validator(mode="after")
    def enforce_production_secrets(self) -> "Settings":
        """Refuse to start in production with default/insecure values."""
        if self.is_production:
            if len(self.secret_key) < 64:
                raise ValueError("SEER_SECRET_KEY must be >= 64 hex chars in production")
            if len(self.webhook_signing_secret) < 32:
                raise ValueError("SEER_WEBHOOK_SIGNING_SECRET must be >= 32 hex chars in production")
            if "localhost" in self.database_url:
                raise ValueError("SEER_DATABASE_URL must not point to localhost in production")
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS origin not permitted in production")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached, validated settings singleton."""
    return Settings()
