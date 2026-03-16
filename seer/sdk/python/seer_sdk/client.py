"""
SEER Python SDK — Client
The main entry point for integrating SEER into any Python AI application.

Usage:
    import seer_sdk as seer

    seer.init(api_key="seer_...")

    # Wrap a model call
    with seer.observe(model_provider="openai", model_id="gpt-4o") as obs:
        response = openai_client.chat.completions.create(...)
        obs.record(response)

    # Evaluate a completion
    result = seer.evaluate(
        prompt="What is the capital of France?",
        completion="The capital of France is Paris.",
        checks=["quality", "relevance", "hallucination"],
    )
"""
from __future__ import annotations

import hashlib
import time
from contextlib import contextmanager
from typing import Any, Generator
from uuid import uuid4

import httpx

from .types import (
    EvalCheck,
    EvaluationRequest,
    EvaluationResponse,
    ObservationRequest,
    ObservationResponse,
    SeerError,
)

_DEFAULT_BASE_URL = "https://api.seerlabs.xyz/v1"
_DEFAULT_TIMEOUT = 10.0
_DEFAULT_MAX_RETRIES = 3


class SeerClient:
    """
    Thread-safe synchronous SEER client.
    For async use, see AsyncSeerClient below.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = _DEFAULT_BASE_URL,
        timeout: float = _DEFAULT_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        environment: str = "production",
    ) -> None:
        if not api_key or len(api_key) < 10:
            raise ValueError("A valid SEER API key is required")

        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._environment = environment
        self._http = httpx.Client(
            base_url=self._base_url,
            headers={
                "X-SEER-API-Key": api_key,
                "Content-Type": "application/json",
                "User-Agent": "seer-python-sdk/1.0.0",
            },
            timeout=timeout,
            follow_redirects=True,
        )
        self._max_retries = max_retries

    # ── Core methods ──────────────────────────────────────────────────────

    def observe(
        self,
        *,
        model_provider: str,
        model_id: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        latency_ms: float,
        status: str = "success",
        prompt: str | None = None,
        completion: str | None = None,
        task_type: str = "chat",
        estimated_cost_usd: float | None = None,
        agent_id: str | None = None,
        chain_id: str | None = None,
        chain_step: int | None = None,
        environment: str | None = None,
        tags: dict[str, str] | None = None,
        client_request_id: str | None = None,
    ) -> ObservationResponse:
        """
        Ingest a single observation. Returns SEER's quality signal synchronously.
        """
        prompt_hash = hashlib.sha256(prompt.encode()).hexdigest() if prompt else None

        payload = ObservationRequest(
            client_request_id=client_request_id or str(uuid4()),
            model_provider=model_provider,
            model_id=model_id,
            task_type=task_type,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            prompt_hash=prompt_hash,
            latency_ms=latency_ms,
            estimated_cost_usd=estimated_cost_usd,
            status=status,
            agent_id=agent_id,
            chain_id=chain_id,
            chain_step=chain_step,
            environment=environment or self._environment,
            tags=tags,
        )

        response = self._post("/observe", payload.model_dump(exclude_none=True))
        return ObservationResponse(**response["data"])

    def evaluate(
        self,
        *,
        prompt: str,
        completion: str,
        checks: list[EvalCheck | str] | None = None,
        thresholds: dict[str, float] | None = None,
        reference_output: str | None = None,
        model_provider: str | None = None,
        model_id: str | None = None,
        observation_id: str | None = None,
    ) -> EvaluationResponse:
        """
        Evaluate a prompt-completion pair. Returns quality scores and prescriptions.
        """
        _checks = [c.value if hasattr(c, "value") else c for c in (checks or ["quality", "relevance", "hallucination"])]

        payload = EvaluationRequest(
            prompt=prompt,
            completion=completion,
            checks=_checks,
            thresholds=thresholds,
            reference_output=reference_output,
            model_provider=model_provider,
            model_id=model_id,
            observation_id=observation_id,
        )

        response = self._post("/evaluate", payload.model_dump(exclude_none=True))
        return EvaluationResponse(**response["data"])

    @contextmanager
    def traced(
        self,
        model_provider: str,
        model_id: str,
        task_type: str = "chat",
        agent_id: str | None = None,
        chain_id: str | None = None,
        tags: dict[str, str] | None = None,
    ) -> Generator["_TraceContext", None, None]:
        """
        Context manager that automatically times a model call and sends the
        observation to SEER on exit.

        Usage:
            with client.traced("openai", "gpt-4o") as trace:
                response = openai_client.chat.completions.create(...)
                trace.set_response(response)
        """
        ctx = _TraceContext(
            client=self,
            model_provider=model_provider,
            model_id=model_id,
            task_type=task_type,
            agent_id=agent_id,
            chain_id=chain_id or str(uuid4()),
            tags=tags,
        )
        ctx._start_time = time.perf_counter()
        try:
            yield ctx
        finally:
            if ctx._response_data:
                ctx._flush()

    # ── Internal ──────────────────────────────────────────────────────────

    def _post(self, path: str, payload: dict) -> dict:
        last_exc: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                response = self._http.post(path, json=payload)
                if response.status_code == 429:
                    retry_after = int(response.headers.get("Retry-After", 2 ** attempt))
                    time.sleep(retry_after)
                    continue
                if response.status_code >= 500:
                    time.sleep(2 ** attempt)
                    continue
                if not response.is_success:
                    body = response.json()
                    raise SeerError(
                        code=body.get("error", {}).get("code", "API_ERROR"),
                        message=body.get("error", {}).get("message", response.text),
                        status_code=response.status_code,
                    )
                return response.json()
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                time.sleep(2 ** attempt)
        raise SeerError(
            code="CONNECTION_ERROR",
            message=f"Failed to reach SEER API after {self._max_retries} retries: {last_exc}",
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "SeerClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


class _TraceContext:
    """Internal context object yielded by SeerClient.traced()."""

    def __init__(self, client: SeerClient, **kwargs: Any) -> None:
        self._client = client
        self._kwargs = kwargs
        self._start_time: float = 0.0
        self._response_data: dict | None = None

    def set_response(
        self,
        *,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        estimated_cost_usd: float | None = None,
        status: str = "success",
        prompt: str | None = None,
        completion: str | None = None,
    ) -> None:
        self._response_data = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "estimated_cost_usd": estimated_cost_usd,
            "status": status,
            "prompt": prompt,
            "completion": completion,
        }

    def _flush(self) -> ObservationResponse | None:
        if not self._response_data:
            return None
        latency_ms = (time.perf_counter() - self._start_time) * 1_000
        try:
            return self._client.observe(
                latency_ms=latency_ms,
                **self._kwargs,
                **self._response_data,
            )
        except SeerError:
            pass  # Never let SEER break the caller's application
        return None


# ─── Async client ─────────────────────────────────────────────────────────────

class AsyncSeerClient:
    """
    Async SEER client for use with asyncio-based frameworks (FastAPI, aiohttp, etc.)
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = _DEFAULT_BASE_URL,
        timeout: float = _DEFAULT_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        environment: str = "production",
    ) -> None:
        if not api_key or len(api_key) < 10:
            raise ValueError("A valid SEER API key is required")

        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._environment = environment
        self._max_retries = max_retries
        self._http = httpx.AsyncClient(
            base_url=self._base_url,
            headers={
                "X-SEER-API-Key": api_key,
                "Content-Type": "application/json",
                "User-Agent": "seer-python-sdk/1.0.0",
            },
            timeout=timeout,
            follow_redirects=True,
        )

    async def observe(self, **kwargs: Any) -> ObservationResponse:
        prompt = kwargs.get("prompt")
        if prompt:
            kwargs.setdefault("prompt_hash", hashlib.sha256(prompt.encode()).hexdigest())
        kwargs.setdefault("client_request_id", str(uuid4()))
        kwargs.setdefault("environment", self._environment)
        response = await self._post("/observe", {k: v for k, v in kwargs.items() if v is not None})
        return ObservationResponse(**response["data"])

    async def evaluate(
        self,
        *,
        prompt: str,
        completion: str,
        checks: list[str] | None = None,
        **kwargs: Any,
    ) -> EvaluationResponse:
        payload = {
            "prompt": prompt,
            "completion": completion,
            "checks": checks or ["quality", "relevance", "hallucination"],
            **{k: v for k, v in kwargs.items() if v is not None},
        }
        response = await self._post("/evaluate", payload)
        return EvaluationResponse(**response["data"])

    async def _post(self, path: str, payload: dict) -> dict:
        import asyncio
        last_exc: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                response = await self._http.post(path, json=payload)
                if response.status_code == 429:
                    retry_after = int(response.headers.get("Retry-After", 2 ** attempt))
                    await asyncio.sleep(retry_after)
                    continue
                if response.status_code >= 500:
                    await asyncio.sleep(2 ** attempt)
                    continue
                if not response.is_success:
                    body = response.json()
                    raise SeerError(
                        code=body.get("error", {}).get("code", "API_ERROR"),
                        message=body.get("error", {}).get("message", response.text),
                        status_code=response.status_code,
                    )
                return response.json()
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                await asyncio.sleep(2 ** attempt)
        raise SeerError(
            code="CONNECTION_ERROR",
            message=f"Failed after {self._max_retries} retries: {last_exc}",
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "AsyncSeerClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()
