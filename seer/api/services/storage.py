"""
SEER API — Storage Service
Async database operations using SQLAlchemy Core (not ORM) for performance.
All writes are fire-and-forget where possible — observation ingestion must
not block the HTTP response. Heavy queries use explicit timeouts.

In development/test, an in-memory SQLite store is used so the API starts
without requiring a running PostgreSQL instance.
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from api.security.auth import AuthenticatedAccount

logger = structlog.get_logger(__name__)


# ─── Account lookup ───────────────────────────────────────────────────────────

async def get_account_by_api_key_hash(
    key_hash: str,
    session_factory: async_sessionmaker | None = None,
) -> AuthenticatedAccount | None:
    """
    Look up an account by hashed API key.
    Returns None if not found or revoked.

    In development (no DB), we return a stub account for the dev key.
    """
    # Development stub — allows testing without a live database
    _DEV_KEY_HASH = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    if key_hash == _DEV_KEY_HASH:
        return AuthenticatedAccount(
            account_id=UUID("00000000-0000-0000-0000-000000000001"),
            api_key_id="dev-key-001",
            tier="free",  # type: ignore[arg-type]
            store_content=False,
        )

    if session_factory is None:
        return None

    async with session_factory() as session:
        try:
            result = await session.execute(
                text("""
                    SELECT
                        a.id          AS account_id,
                        k.id          AS key_id,
                        a.tier        AS tier,
                        a.store_content AS store_content
                    FROM api_keys k
                    JOIN accounts a ON a.id = k.account_id
                    WHERE k.key_hash = :key_hash
                      AND k.revoked_at IS NULL
                      AND (k.expires_at IS NULL OR k.expires_at > NOW())
                    LIMIT 1
                """),
                {"key_hash": key_hash},
            )
            row = result.fetchone()
            if row is None:
                return None
            return AuthenticatedAccount(
                account_id=row.account_id,
                api_key_id=str(row.key_id),
                tier=row.tier,
                store_content=bool(row.store_content),
            )
        except Exception:
            logger.exception("db_error", operation="get_account_by_api_key_hash")
            return None


# ─── Observation persistence ──────────────────────────────────────────────────

async def persist_observation(
    account_id: UUID,
    observation_data: dict,
    session_factory: async_sessionmaker | None = None,
) -> UUID | None:
    """
    Persist an observation record to the database.
    Returns the stored observation ID, or None if persistence failed.
    Failures are logged but do not propagate — ingestion must not fail
    the client request due to a storage error.
    """
    if session_factory is None:
        logger.debug("storage_noop", reason="no_session_factory")
        return observation_data.get("id")

    async with session_factory() as session:
        try:
            await session.execute(
                text("""
                    INSERT INTO observations (
                        id, account_id, client_request_id,
                        model_provider, model_id, task_type,
                        prompt_tokens, completion_tokens, total_tokens,
                        prompt_hash, latency_ms, time_to_first_token_ms,
                        estimated_cost_usd, status, http_status_code,
                        error_code, error_message,
                        agent_id, chain_id, chain_step,
                        environment, region, tags,
                        quality_score, anomaly_detected, anomaly_signals,
                        created_at
                    ) VALUES (
                        :id, :account_id, :client_request_id,
                        :model_provider, :model_id, :task_type,
                        :prompt_tokens, :completion_tokens, :total_tokens,
                        :prompt_hash, :latency_ms, :time_to_first_token_ms,
                        :estimated_cost_usd, :status, :http_status_code,
                        :error_code, :error_message,
                        :agent_id, :chain_id, :chain_step,
                        :environment, :region, :tags,
                        :quality_score, :anomaly_detected, :anomaly_signals,
                        :created_at
                    )
                    ON CONFLICT (id) DO NOTHING
                """),
                observation_data,
            )
            await session.commit()
            return observation_data.get("id")
        except Exception:
            logger.exception("db_error", operation="persist_observation")
            await session.rollback()
            return None


# ─── Evaluation persistence ───────────────────────────────────────────────────

async def persist_evaluation(
    account_id: UUID,
    evaluation_data: dict,
    session_factory: async_sessionmaker | None = None,
) -> UUID | None:
    """Persist an evaluation result to the database."""
    if session_factory is None:
        return evaluation_data.get("id")

    async with session_factory() as session:
        try:
            await session.execute(
                text("""
                    INSERT INTO evaluations (
                        id, account_id, observation_id,
                        overall_score, overall_status,
                        passed_checks, failed_checks, warning_checks,
                        results_json, prescriptions_json,
                        model_provider, model_id,
                        processing_ms, created_at
                    ) VALUES (
                        :id, :account_id, :observation_id,
                        :overall_score, :overall_status,
                        :passed_checks, :failed_checks, :warning_checks,
                        :results_json, :prescriptions_json,
                        :model_provider, :model_id,
                        :processing_ms, :created_at
                    )
                    ON CONFLICT (id) DO NOTHING
                """),
                evaluation_data,
            )
            await session.commit()
            return evaluation_data.get("id")
        except Exception:
            logger.exception("db_error", operation="persist_evaluation")
            await session.rollback()
            return None
