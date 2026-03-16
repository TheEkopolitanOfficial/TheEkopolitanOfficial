"""
SEER API — Request / Webhook Signing
HMAC-SHA256 signing for:
  1. Webhook delivery — SEER signs outbound payloads so receivers can verify
     the payload came from SEER and has not been tampered with.
  2. Inbound request signing (optional, for high-security deployments) — SDK
     signs requests and SEER verifies before processing.

All comparisons are constant-time to prevent timing oracle attacks.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any

from fastapi import HTTPException, Request, status

from api.config import get_settings

settings = get_settings()

_SIGNATURE_HEADER = "X-SEER-Signature"
_TIMESTAMP_HEADER = "X-SEER-Timestamp"
_MAX_CLOCK_SKEW_SECONDS = 300  # 5-minute replay protection window


# ─── Webhook signing (outbound) ───────────────────────────────────────────────

def sign_webhook_payload(payload_bytes: bytes, timestamp: int | None = None) -> dict[str, str]:
    """
    Sign a webhook payload.
    Returns the headers to attach to the outbound webhook request.

    Signature scheme:
        signed_content = f"{timestamp}.{payload_hex}"
        signature = HMAC-SHA256(secret, signed_content)

    This matches the Stripe/GitHub webhook signature convention that
    most engineering teams are already familiar with.
    """
    ts = timestamp or int(time.time())
    payload_hex = payload_bytes.hex()
    signed_content = f"{ts}.{payload_hex}".encode()
    signature = hmac.new(
        settings.webhook_signing_secret.encode(),
        signed_content,
        hashlib.sha256,
    ).hexdigest()

    return {
        _TIMESTAMP_HEADER: str(ts),
        _SIGNATURE_HEADER: f"sha256={signature}",
    }


def verify_webhook_signature(
    payload_bytes: bytes,
    signature_header: str,
    timestamp_header: str,
    secret: str | None = None,
) -> bool:
    """
    Verify an inbound webhook came from SEER.
    Call this in your webhook receiver.

    Returns True if valid, raises ValueError with detail if invalid.
    """
    _secret = (secret or settings.webhook_signing_secret).encode()

    # 1. Parse timestamp and enforce replay window
    try:
        ts = int(timestamp_header)
    except ValueError as exc:
        raise ValueError(f"Invalid {_TIMESTAMP_HEADER} header") from exc

    age = abs(time.time() - ts)
    if age > _MAX_CLOCK_SKEW_SECONDS:
        raise ValueError(
            f"Webhook timestamp is {int(age)}s old — outside the {_MAX_CLOCK_SKEW_SECONDS}s window"
        )

    # 2. Reconstruct signed content
    payload_hex = payload_bytes.hex()
    signed_content = f"{ts}.{payload_hex}".encode()

    # 3. Compute expected signature
    expected = "sha256=" + hmac.new(_secret, signed_content, hashlib.sha256).hexdigest()

    # 4. Constant-time comparison
    return hmac.compare_digest(expected.encode(), signature_header.encode())


# ─── Inbound request signing (optional, high-security) ───────────────────────

def sign_request(
    method: str,
    path: str,
    body_bytes: bytes,
    timestamp: int | None = None,
    api_key: str = "",
) -> dict[str, str]:
    """
    Sign an outbound API request (used by the SDK in high-security mode).

    Signed string:
        f"{method}\n{path}\n{timestamp}\n{body_sha256}"
    """
    ts = timestamp or int(time.time())
    body_hash = hashlib.sha256(body_bytes).hexdigest()
    to_sign = f"{method.upper()}\n{path}\n{ts}\n{body_hash}".encode()

    # Use a per-request HMAC derived from the API key to avoid key exposure
    derived_key = hashlib.sha256((api_key + str(ts)).encode()).digest()
    sig = hmac.new(derived_key, to_sign, hashlib.sha256).hexdigest()

    return {
        _TIMESTAMP_HEADER: str(ts),
        _SIGNATURE_HEADER: f"sha256={sig}",
    }


async def verify_inbound_request_signature(request: Request, api_key: str) -> None:
    """
    FastAPI dependency — verifies an HMAC-signed inbound request.
    Only enforced when the client sends the X-SEER-Signature header.
    If the header is absent, signing is skipped (optional mode).
    """
    sig_header = request.headers.get(_SIGNATURE_HEADER)
    if not sig_header:
        return  # Signing is opt-in — skip if header not present

    ts_header = request.headers.get(_TIMESTAMP_HEADER)
    if not ts_header:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{_TIMESTAMP_HEADER} header required when {_SIGNATURE_HEADER} is present",
        )

    body = await request.body()

    try:
        ts = int(ts_header)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid timestamp")

    age = abs(time.time() - ts)
    if age > _MAX_CLOCK_SKEW_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Request timestamp expired ({int(age)}s old)",
        )

    method = request.method
    path = request.url.path
    body_hash = hashlib.sha256(body).hexdigest()
    to_sign = f"{method.upper()}\n{path}\n{ts}\n{body_hash}".encode()
    derived_key = hashlib.sha256((api_key + ts_header).encode()).digest()
    expected = "sha256=" + hmac.new(derived_key, to_sign, hashlib.sha256).hexdigest()

    if not hmac.compare_digest(expected.encode(), sig_header.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Request signature verification failed",
        )
