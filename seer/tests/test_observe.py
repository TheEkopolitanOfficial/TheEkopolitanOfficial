"""Tests for POST /v1/observe and POST /v1/observe/batch."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_observe_success(client, valid_observation_payload):
    resp = await client.post("/v1/observe", json=valid_observation_payload)
    assert resp.status_code == 201
    body = resp.json()
    assert body["ok"] is True
    data = body["data"]
    assert "observation_id" in data
    assert data["status"] in ("healthy", "degraded", "anomaly", "error")
    assert isinstance(data["quality_score"], float)
    assert isinstance(data["anomaly_detected"], bool)
    assert isinstance(data["signals"], list)
    assert len(data["signals"]) > 0


@pytest.mark.asyncio
async def test_observe_returns_request_id_header(client, valid_observation_payload):
    resp = await client.post("/v1/observe", json=valid_observation_payload)
    assert "x-request-id" in resp.headers


@pytest.mark.asyncio
async def test_observe_rate_limit_headers_present(client, valid_observation_payload):
    resp = await client.post("/v1/observe", json=valid_observation_payload)
    assert "x-ratelimit-limit-minute" in resp.headers
    assert "x-ratelimit-remaining-minute" in resp.headers


@pytest.mark.asyncio
async def test_observe_error_status(client, valid_observation_payload):
    payload = {**valid_observation_payload, "status": "error", "error_code": "MODEL_ERROR"}
    resp = await client.post("/v1/observe", json=payload)
    assert resp.status_code == 201
    body = resp.json()
    assert body["data"]["status"] == "error"


@pytest.mark.asyncio
async def test_observe_with_hardware_context(client, valid_observation_payload):
    payload = {
        **valid_observation_payload,
        "hardware": {
            "hardware_id": "node-edge-001",
            "hardware_type": "edge_arm",
            "model_name": "ARM Cortex-A53",
            "gpu_utilisation_pct": 45.2,
            "memory_used_mb": 512.0,
            "memory_total_mb": 2048.0,
            "tokens_per_second": 18.5,
            "quantisation": "INT8",
        },
    }
    resp = await client.post("/v1/observe", json=payload)
    assert resp.status_code == 201
    signals = resp.json()["data"]["signals"]
    signal_names = [s["name"] for s in signals]
    assert "gpu_utilisation" in signal_names
    assert "tokens_per_second" in signal_names


@pytest.mark.asyncio
async def test_observe_anomaly_hot_hardware(client, valid_observation_payload):
    payload = {
        **valid_observation_payload,
        "hardware": {
            "hardware_id": "node-edge-002",
            "hardware_type": "edge_arm",
            "temperature_celsius": 92.0,  # Above 85°C threshold
            "memory_used_mb": 1900.0,
            "memory_total_mb": 2048.0,
        },
    }
    resp = await client.post("/v1/observe", json=payload)
    assert resp.status_code == 201


@pytest.mark.asyncio
async def test_observe_missing_required_fields(client):
    resp = await client.post("/v1/observe", json={"model_provider": "openai"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_observe_invalid_tag_count(client, valid_observation_payload):
    payload = {
        **valid_observation_payload,
        "tags": {f"key_{i}": f"value_{i}" for i in range(25)},  # exceeds 20
    }
    resp = await client.post("/v1/observe", json=payload)
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_observe_unauthenticated(app):
    from httpx import ASGITransport, AsyncClient
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        resp = await c.post("/v1/observe", json={"model_provider": "openai"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_observe_batch(client, valid_observation_payload):
    batch = [valid_observation_payload] * 3
    resp = await client.post("/v1/observe/batch", json=batch)
    assert resp.status_code == 201
    body = resp.json()
    assert body["ok"] is True
    assert isinstance(body["data"], list)
    assert len(body["data"]) == 3


@pytest.mark.asyncio
async def test_observe_batch_too_large(client, valid_observation_payload):
    batch = [valid_observation_payload] * 101
    resp = await client.post("/v1/observe/batch", json=batch)
    assert resp.status_code == 422
