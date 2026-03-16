"""
SEER API — /v1/observe Router
Ingests a single inference observation, scores it, runs anomaly detection,
persists it (fire-and-forget), and returns a SEER signal in <10ms.

The design principle: the SDK wraps every model call with one line of code.
SEER should add zero meaningful latency to production inference pipelines.

POST /v1/observe
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response

from api.config import get_settings
from api.models.response import (
    ApiResponse,
    ResponseMeta,
    SeerObserveResponse,
    SeerSignal,
    SeerStatus,
)
from api.models.telemetry import ObservationCreate
from api.security import AuthenticatedAccount, get_current_account, get_rate_limiter, RateLimiter
from api.services.anomaly import detect_anomalies
from api.services.scorer import score_observation
from api.services.storage import persist_observation

router = APIRouter(prefix="/observe", tags=["Observe"])
settings = get_settings()
logger = structlog.get_logger(__name__)


@router.post(
    "",
    response_model=ApiResponse[SeerObserveResponse],
    summary="Ingest an inference observation",
    description=(
        "Record a single model inference event. SEER scores it, detects anomalies, "
        "and returns a quality signal in real time. The raw request body is never "
        "logged — only the hashes and metadata you provide."
    ),
    status_code=201,
)
async def observe(
    payload: ObservationCreate,
    request: Request,
    background_tasks: BackgroundTasks,
    account: Annotated[AuthenticatedAccount, Depends(get_current_account)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    response: Response,
) -> ApiResponse[SeerObserveResponse]:
    start = time.perf_counter()
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))

    # 1. Rate limit check (raises 429 if exceeded)
    rl_state = await rate_limiter.check(str(account.account_id), account.tier)
    _attach_rate_limit_headers(response, rl_state)

    # 2. Strip raw content if account has not opted in
    if not account.store_content:
        payload.prompt = None
        payload.completion = None

    # 3. Fast observation scoring (metadata-only, < 1ms)
    obs_score = score_observation(payload)

    # 4. Anomaly detection against rolling window
    anomaly = await detect_anomalies(
        obs=payload,
        obs_score=obs_score.score,
        account_id=str(account.account_id),
        redis_client=request.app.state.redis,
    )

    # 5. Build the SEER status signal
    seer_status = _derive_status(payload, obs_score.score, anomaly.detected)

    # 6. Materialise the signals list
    signals = _build_signals(payload, obs_score, anomaly)

    # 7. Assign a server-side observation ID
    observation_id = uuid.uuid4()

    # 8. Persist asynchronously — never block the response
    obs_record = {
        "id": observation_id,
        "account_id": account.account_id,
        "client_request_id": payload.client_request_id,
        "model_provider": payload.model_provider,
        "model_id": payload.model_id,
        "task_type": payload.task_type,
        "prompt_tokens": payload.prompt_tokens,
        "completion_tokens": payload.completion_tokens,
        "total_tokens": payload.total_tokens,
        "prompt_hash": payload.prompt_hash,
        "latency_ms": payload.latency_ms,
        "time_to_first_token_ms": payload.time_to_first_token_ms,
        "estimated_cost_usd": payload.estimated_cost_usd,
        "status": payload.status.value,
        "http_status_code": payload.http_status_code,
        "error_code": payload.error_code,
        "error_message": payload.error_message,
        "agent_id": payload.agent_id,
        "chain_id": payload.chain_id,
        "chain_step": payload.chain_step,
        "environment": payload.environment,
        "region": payload.region,
        "tags": payload.tags,
        "quality_score": obs_score.score,
        "anomaly_detected": anomaly.detected,
        "anomaly_signals": anomaly.signals if anomaly.signals else None,
        "created_at": __import__("datetime").datetime.utcnow(),
    }

    background_tasks.add_task(
        persist_observation,
        account_id=account.account_id,
        observation_data=obs_record,
        session_factory=getattr(request.app.state, "session_factory", None),
    )

    processing_ms = (time.perf_counter() - start) * 1_000

    logger.info(
        "observation_ingested",
        observation_id=str(observation_id),
        model=f"{payload.model_provider}/{payload.model_id}",
        score=obs_score.score,
        anomaly=anomaly.detected,
        processing_ms=round(processing_ms, 2),
    )

    return ApiResponse(
        data=SeerObserveResponse(
            observation_id=observation_id,
            status=seer_status,
            quality_score=obs_score.score,
            anomaly_detected=anomaly.detected,
            anomaly_signals=anomaly.signals if anomaly.detected else None,
            prescription=anomaly.prescription if anomaly.detected else None,
            signals=signals,
        ),
        meta=ResponseMeta(
            request_id=__import__("uuid").UUID(request_id) if len(request_id) == 36 else uuid.uuid4(),
            processing_ms=round(processing_ms, 2),
        ),
    )


@router.post(
    "/batch",
    response_model=ApiResponse[list[SeerObserveResponse]],
    summary="Ingest a batch of observations",
    description=(
        "Ingest up to 100 observations in a single request. "
        "Useful for flushing buffered observations from edge nodes."
    ),
    status_code=201,
)
async def observe_batch(
    payloads: list[ObservationCreate],
    request: Request,
    background_tasks: BackgroundTasks,
    account: Annotated[AuthenticatedAccount, Depends(get_current_account)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    response: Response,
) -> ApiResponse[list[SeerObserveResponse]]:
    start = time.perf_counter()
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))

    if len(payloads) > 100:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail="Batch size must not exceed 100 observations")

    # Count as N requests against rate limit
    for _ in payloads:
        rl_state = await rate_limiter.check(str(account.account_id), account.tier)
    _attach_rate_limit_headers(response, rl_state)

    results = await asyncio.gather(
        *[_process_single(obs, account, request, background_tasks) for obs in payloads],
        return_exceptions=True,
    )

    responses = []
    for obs, result in zip(payloads, results):
        if isinstance(result, Exception):
            logger.warning("batch_item_error", error=str(result))
            continue
        responses.append(result)

    processing_ms = (time.perf_counter() - start) * 1_000
    return ApiResponse(
        data=responses,
        meta=ResponseMeta(
            request_id=uuid.uuid4(),
            processing_ms=round(processing_ms, 2),
        ),
    )


async def _process_single(
    payload: ObservationCreate,
    account: AuthenticatedAccount,
    request: Request,
    background_tasks: BackgroundTasks,
) -> SeerObserveResponse:
    if not account.store_content:
        payload.prompt = None
        payload.completion = None

    obs_score = score_observation(payload)
    anomaly = await detect_anomalies(
        obs=payload,
        obs_score=obs_score.score,
        account_id=str(account.account_id),
        redis_client=request.app.state.redis,
    )
    seer_status = _derive_status(payload, obs_score.score, anomaly.detected)
    signals = _build_signals(payload, obs_score, anomaly)
    observation_id = uuid.uuid4()

    return SeerObserveResponse(
        observation_id=observation_id,
        status=seer_status,
        quality_score=obs_score.score,
        anomaly_detected=anomaly.detected,
        anomaly_signals=anomaly.signals if anomaly.detected else None,
        prescription=anomaly.prescription if anomaly.detected else None,
        signals=signals,
    )


def _derive_status(payload: ObservationCreate, score: float, anomaly: bool) -> SeerStatus:
    from api.models.telemetry import ObservationStatus
    if payload.status != ObservationStatus.SUCCESS:
        return SeerStatus.ERROR
    if anomaly:
        return SeerStatus.ANOMALY
    if score < 60:
        return SeerStatus.DEGRADED
    return SeerStatus.HEALTHY


def _build_signals(payload: ObservationCreate, obs_score, anomaly) -> list[SeerSignal]:
    from api.models.response import SeerStatus as St

    signals = [
        SeerSignal(
            name="quality_score",
            value=obs_score.score,
            unit="score",
            status=St.HEALTHY if obs_score.score >= 70 else St.DEGRADED,
        ),
        SeerSignal(
            name="latency",
            value=payload.latency_ms,
            unit="ms",
            status=St.HEALTHY if payload.latency_ms <= 3_000 else St.DEGRADED,
        ),
        SeerSignal(
            name="total_tokens",
            value=payload.total_tokens,
            unit="tokens",
            status=St.HEALTHY,
        ),
    ]

    if payload.estimated_cost_usd is not None:
        signals.append(SeerSignal(
            name="estimated_cost",
            value=round(payload.estimated_cost_usd, 6),
            unit="usd",
            status=St.HEALTHY if payload.estimated_cost_usd < 0.10 else St.DEGRADED,
        ))

    if payload.hardware:
        hw = payload.hardware
        if hw.gpu_utilisation_pct is not None:
            signals.append(SeerSignal(
                name="gpu_utilisation",
                value=hw.gpu_utilisation_pct,
                unit="percent",
                status=St.HEALTHY if hw.gpu_utilisation_pct < 90 else St.DEGRADED,
            ))
        if hw.tokens_per_second is not None:
            signals.append(SeerSignal(
                name="tokens_per_second",
                value=hw.tokens_per_second,
                unit="tps",
                status=St.HEALTHY,
            ))

    if anomaly.detected:
        for signal_name in (anomaly.signals or []):
            signals.append(SeerSignal(
                name="anomaly_signal",
                value=signal_name,
                status=St.ANOMALY,
            ))

    return signals


def _attach_rate_limit_headers(response: Response, rl_state) -> None:
    response.headers["X-RateLimit-Limit-Minute"] = str(rl_state.rpm_limit)
    response.headers["X-RateLimit-Remaining-Minute"] = str(
        max(0, rl_state.rpm_limit - rl_state.rpm_used)
    )
    response.headers["X-RateLimit-Limit-Day"] = str(rl_state.rpd_limit)
    response.headers["X-RateLimit-Remaining-Day"] = str(
        max(0, rl_state.rpd_limit - rl_state.rpd_used)
    )
