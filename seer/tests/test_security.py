"""Tests for security layer: auth, rate limiting, HMAC signing, headers."""
from __future__ import annotations

import pytest

from api.security.auth import generate_api_key, verify_api_key
from api.security.signing import sign_webhook_payload, verify_webhook_signature


# ── API Key utilities ─────────────────────────────────────────────────────────

def test_generate_api_key_format():
    raw, key_hash = generate_api_key()
    assert raw.startswith("seer_")
    assert len(raw) > 32
    assert len(key_hash) == 64  # SHA-256 hex


def test_verify_api_key_correct():
    raw, key_hash = generate_api_key()
    assert verify_api_key(raw, key_hash) is True


def test_verify_api_key_wrong():
    raw, key_hash = generate_api_key()
    assert verify_api_key("wrong_key", key_hash) is False


def test_verify_api_key_timing_safe():
    """Both correct and incorrect comparisons should take similar time."""
    import time
    raw, key_hash = generate_api_key()
    iterations = 1000

    start = time.perf_counter()
    for _ in range(iterations):
        verify_api_key(raw, key_hash)
    correct_time = time.perf_counter() - start

    start = time.perf_counter()
    for _ in range(iterations):
        verify_api_key("x" * len(raw), key_hash)
    wrong_time = time.perf_counter() - start

    # Timing difference should be < 5x (constant-time guarantee)
    ratio = max(correct_time, wrong_time) / min(correct_time, wrong_time)
    assert ratio < 5, f"Timing ratio {ratio:.1f}x suggests non-constant-time comparison"


# ── Webhook signing ───────────────────────────────────────────────────────────

def test_webhook_sign_and_verify():
    payload = b'{"event":"anomaly","score":42.5}'
    headers = sign_webhook_payload(payload)
    assert "X-SEER-Timestamp" in headers
    assert "X-SEER-Signature" in headers
    assert headers["X-SEER-Signature"].startswith("sha256=")

    result = verify_webhook_signature(
        payload,
        signature_header=headers["X-SEER-Signature"],
        timestamp_header=headers["X-SEER-Timestamp"],
    )
    assert result is True


def test_webhook_tampered_payload_rejected():
    payload = b'{"event":"anomaly"}'
    headers = sign_webhook_payload(payload)
    tampered = b'{"event":"anomaly","injected":true}'
    result = verify_webhook_signature(
        tampered,
        signature_header=headers["X-SEER-Signature"],
        timestamp_header=headers["X-SEER-Timestamp"],
    )
    assert result is False


def test_webhook_expired_timestamp_rejected():
    import time
    old_ts = int(time.time()) - 400  # 400s ago, past 300s window
    payload = b'{"test": true}'
    headers = sign_webhook_payload(payload, timestamp=old_ts)

    with pytest.raises(ValueError, match="outside the"):
        verify_webhook_signature(
            payload,
            signature_header=headers["X-SEER-Signature"],
            timestamp_header=headers["X-SEER-Timestamp"],
        )


# ── Security headers ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_security_headers_present(client, valid_observation_payload):
    resp = await client.post("/v1/observe", json=valid_observation_payload)
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("x-xss-protection") == "1; mode=block"
    assert "content-security-policy" in resp.headers


@pytest.mark.asyncio
async def test_no_server_header_leakage(client, valid_observation_payload):
    resp = await client.post("/v1/observe", json=valid_observation_payload)
    assert "server" not in resp.headers or resp.headers["server"] == ""


# ── Authentication ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_missing_api_key_returns_401(app):
    from httpx import ASGITransport, AsyncClient
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        resp = await c.post("/v1/observe", json={"model_provider": "openai"})
    assert resp.status_code == 401
    body = resp.json()
    assert body["ok"] is False


@pytest.mark.asyncio
async def test_short_api_key_returns_401(app):
    from httpx import ASGITransport, AsyncClient
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
        headers={"X-SEER-API-Key": "short"},
    ) as c:
        resp = await c.post("/v1/observe", json={"model_provider": "openai"})
    assert resp.status_code == 401


# ── Health endpoint ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_health_endpoint(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "uptime_seconds" in body
    assert "checks" in body


@pytest.mark.asyncio
async def test_health_no_auth_required(app):
    from httpx import ASGITransport, AsyncClient
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        resp = await c.get("/health")
    assert resp.status_code == 200
