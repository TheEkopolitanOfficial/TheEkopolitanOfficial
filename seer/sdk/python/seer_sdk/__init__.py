"""
SEER Python SDK
One import. One API key. Complete AI clarity.

    import seer_sdk as seer
    seer.init(api_key="seer_...")

    # Observe
    result = seer.observe(
        model_provider="openai",
        model_id="gpt-4o",
        prompt_tokens=120,
        completion_tokens=240,
        total_tokens=360,
        latency_ms=820.5,
    )

    # Evaluate
    result = seer.evaluate(
        prompt="What is the capital of France?",
        completion="The capital of France is Paris.",
    )
"""
from __future__ import annotations

from typing import Any

from .client import AsyncSeerClient, SeerClient
from .types import EvalCheck, EvaluationResponse, ObservationResponse, SeerError

__version__ = "1.0.0"
__all__ = [
    "SeerClient", "AsyncSeerClient",
    "EvalCheck", "EvaluationResponse", "ObservationResponse", "SeerError",
    "init", "observe", "evaluate",
]

_default_client: SeerClient | None = None


def init(
    api_key: str,
    base_url: str = "https://api.seerlabs.xyz/v1",
    environment: str = "production",
    **kwargs: Any,
) -> SeerClient:
    """
    Initialise the default global SEER client.
    Call once at application startup.
    """
    global _default_client
    _default_client = SeerClient(api_key=api_key, base_url=base_url, environment=environment, **kwargs)
    return _default_client


def _get_client() -> SeerClient:
    if _default_client is None:
        raise SeerError(
            code="NOT_INITIALISED",
            message="Call seer.init(api_key='...') before using module-level functions",
        )
    return _default_client


def observe(**kwargs: Any) -> ObservationResponse:
    """Send an observation using the default client."""
    return _get_client().observe(**kwargs)


def evaluate(**kwargs: Any) -> EvaluationResponse:
    """Run an evaluation using the default client."""
    return _get_client().evaluate(**kwargs)
