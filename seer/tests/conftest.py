"""Shared test fixtures."""
from __future__ import annotations

import pytest
import pytest_asyncio
from fakeredis.aioredis import FakeRedis
from httpx import ASGITransport, AsyncClient

from api.main import create_app
from api.security.rate_limiter import RateLimiter


@pytest.fixture()
def app():
    return create_app()


@pytest_asyncio.fixture()
async def fake_redis():
    return FakeRedis(decode_responses=True)


@pytest_asyncio.fixture()
async def client(app, fake_redis):
    app.state.redis = fake_redis
    app.state.rate_limiter = RateLimiter(fake_redis)
    app.state.session_factory = None

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
        headers={"X-SEER-API-Key": "seer_test_key_for_development_only_00000000"},
    ) as c:
        yield c


@pytest.fixture()
def valid_observation_payload():
    return {
        "model_provider": "openai",
        "model_id": "gpt-4o",
        "task_type": "chat",
        "prompt_tokens": 120,
        "completion_tokens": 240,
        "total_tokens": 360,
        "latency_ms": 820.5,
        "status": "success",
        "environment": "test",
        "tags": {"feature": "search", "version": "v2"},
    }


@pytest.fixture()
def valid_evaluation_payload():
    return {
        "prompt": "What is the capital of France?",
        "completion": "The capital of France is Paris, a major European city known for the Eiffel Tower.",
        "checks": ["quality", "relevance", "hallucination", "coherence"],
        "model_provider": "openai",
        "model_id": "gpt-4o",
    }
