"""
SEER API — /v1/evaluate Router
Runs semantic evaluation checks on a prompt-completion pair and returns
a structured quality report with prescriptions.

Unlike /observe (which works from metadata alone), /evaluate requires the
actual prompt and completion text. The caller controls which checks to run
and can override per-check thresholds.

POST /v1/evaluate
"""
from __future__ import annotations

import time
import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response

from api.config import get_settings
from api.models.evaluation import EvaluationCreate
from api.models.response import ApiResponse, ResponseMeta, SeerEvaluateResponse, SeerStatus
from api.security import AuthenticatedAccount, get_current_account, get_rate_limiter, RateLimiter
from api.services.scorer import run_evaluation
from api.services.storage import persist_evaluation

router = APIRouter(prefix="/evaluate", tags=["Evaluate"])
settings = get_settings()
logger = structlog.get_logger(__name__)


@router.post(
    "",
    response_model=ApiResponse[SeerEvaluateResponse],
    summary="Evaluate a prompt-completion pair",
    description=(
        "Run one or more evaluation checks against a prompt and completion. "
        "Returns a quality score, per-check results, and prescriptions. "
        "Link to an observation with observation_id to build a full trace."
    ),
    status_code=200,
)
async def evaluate(
    payload: EvaluationCreate,
    request: Request,
    background_tasks: BackgroundTasks,
    account: Annotated[AuthenticatedAccount, Depends(get_current_account)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    response: Response,
) -> ApiResponse[SeerEvaluateResponse]:
    start = time.perf_counter()
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))

    # 1. Rate limit check
    rl_state = await rate_limiter.check(str(account.account_id), account.tier)
    _attach_rate_limit_headers(response, rl_state)

    # 2. Run all requested checks
    result = await run_evaluation(payload, account_id=str(account.account_id))

    # 3. Derive top-level SEER status
    from api.models.evaluation import EvalStatus
    if result.overall_status == EvalStatus.FAILED:
        seer_status = SeerStatus.ANOMALY
    elif result.overall_status == EvalStatus.WARNING:
        seer_status = SeerStatus.DEGRADED
    else:
        seer_status = SeerStatus.HEALTHY

    # 4. Persist asynchronously
    eval_data = {
        "id": result.id,
        "account_id": account.account_id,
        "observation_id": payload.observation_id,
        "overall_score": result.overall_score,
        "overall_status": result.overall_status.value,
        "passed_checks": result.passed_checks,
        "failed_checks": result.failed_checks,
        "warning_checks": result.warning_checks,
        "results_json": __import__("json").dumps([r.model_dump() for r in result.results], default=str),
        "prescriptions_json": __import__("json").dumps(
            [p.model_dump() for p in result.prescriptions], default=str
        ),
        "model_provider": payload.model_provider,
        "model_id": payload.model_id,
        "processing_ms": result.processing_ms,
        "created_at": result.created_at,
    }
    background_tasks.add_task(
        persist_evaluation,
        account_id=account.account_id,
        evaluation_data=eval_data,
        session_factory=getattr(request.app.state, "session_factory", None),
    )

    processing_ms = (time.perf_counter() - start) * 1_000

    logger.info(
        "evaluation_complete",
        evaluation_id=str(result.id),
        overall_score=result.overall_score,
        overall_status=result.overall_status.value,
        checks=len(result.results),
        prescriptions=len(result.prescriptions),
        processing_ms=round(processing_ms, 2),
    )

    return ApiResponse(
        data=SeerEvaluateResponse(
            evaluation_id=result.id,
            status=seer_status,
            overall_score=result.overall_score,
            overall_status=result.overall_status.value,
            passed=result.passed_checks,
            failed=result.failed_checks,
            warnings=result.warning_checks,
            results=[r.model_dump() for r in result.results],
            prescriptions=[p.model_dump() for p in result.prescriptions],
            processing_ms=round(processing_ms, 2),
        ),
        meta=ResponseMeta(
            request_id=uuid.uuid4(),
            processing_ms=round(processing_ms, 2),
        ),
    )


def _attach_rate_limit_headers(response: Response, rl_state) -> None:
    response.headers["X-RateLimit-Limit-Minute"] = str(rl_state.rpm_limit)
    response.headers["X-RateLimit-Remaining-Minute"] = str(
        max(0, rl_state.rpm_limit - rl_state.rpm_used)
    )
    response.headers["X-RateLimit-Limit-Day"] = str(rl_state.rpd_limit)
    response.headers["X-RateLimit-Remaining-Day"] = str(
        max(0, rl_state.rpd_limit - rl_state.rpd_used)
    )
