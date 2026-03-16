"""
SEER API — Authentication & Authorisation
Supports two authentication mechanisms:
  1. API key (X-SEER-API-Key header)  — for SDK/server-to-server calls
  2. JWT Bearer token                 — for dashboard/web session calls

API keys are stored as SHA-256 hashes — the raw key is shown once at creation
and never stored. Verification is constant-time to prevent timing attacks.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel

from api.config import Tier, get_settings

settings = get_settings()

# ─── Security scheme declarations ─────────────────────────────────────────────

_api_key_scheme = APIKeyHeader(
    name=settings.api_key_header,
    auto_error=False,
    description="API key for server-to-server authentication",
)

_bearer_scheme = HTTPBearer(
    auto_error=False,
    description="JWT Bearer token for dashboard/web sessions",
)

# ─── Token models ─────────────────────────────────────────────────────────────

class TokenPayload(BaseModel):
    sub: str           # account ID (UUID string)
    kid: str           # API key ID (for audit trails)
    tier: Tier         # billing tier
    exp: int           # expiry timestamp
    iat: int           # issued-at timestamp
    jti: str           # JWT ID (for revocation)


class AuthenticatedAccount(BaseModel):
    """Attached to every authenticated request as request.state.account."""
    account_id: UUID
    api_key_id: str
    tier: Tier
    store_content: bool = False   # whether raw prompts/completions may be stored


# ─── API Key utilities ────────────────────────────────────────────────────────

def generate_api_key() -> tuple[str, str]:
    """
    Generate a new API key.
    Returns (raw_key, key_hash).
    The raw key is shown once; only key_hash is persisted.
    """
    raw = "seer_" + secrets.token_urlsafe(40)
    key_hash = _hash_api_key(raw)
    return raw, key_hash


def _hash_api_key(raw_key: str) -> str:
    """SHA-256 hash of an API key. Constant-time safe via hmac.digest."""
    return hashlib.sha256(raw_key.encode()).hexdigest()


def verify_api_key(raw_key: str, stored_hash: str) -> bool:
    """
    Constant-time comparison of a raw key against its stored hash.
    Prevents timing attacks that could enumerate valid keys.
    """
    candidate_hash = _hash_api_key(raw_key).encode()
    return hmac.compare_digest(candidate_hash, stored_hash.encode())


# ─── JWT utilities ────────────────────────────────────────────────────────────

def create_access_token(
    account_id: UUID,
    api_key_id: str,
    tier: Tier,
    expires_delta: timedelta | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.jwt_access_token_expire_minutes))
    payload: dict[str, Any] = {
        "sub": str(account_id),
        "kid": api_key_id,
        "tier": tier.value,
        "exp": int(expire.timestamp()),
        "iat": int(now.timestamp()),
        "jti": secrets.token_hex(16),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> TokenPayload:
    """
    Decode and validate a JWT. Raises HTTPException on any failure.
    The jose library validates expiry, algorithm, and signature automatically.
    """
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"verify_exp": True},
        )
        return TokenPayload(**payload)
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


# ─── Dependency: resolve authenticated account ────────────────────────────────

async def _lookup_account_by_api_key(raw_key: str) -> AuthenticatedAccount:
    """
    Resolve an API key to an account.

    In production this queries the database. Here we include the interface
    contract — the real implementation is in services/storage.py.
    Raises 401 if the key is not found or revoked.
    """
    # Import here to avoid circular dependency
    from api.services.storage import get_account_by_api_key_hash

    key_hash = _hash_api_key(raw_key)
    account = await get_account_by_api_key_hash(key_hash)

    if account is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={settings.api_key_header: "required"},
        )
    return account


async def get_current_account(
    api_key: str | None = Security(_api_key_scheme),
    bearer: HTTPAuthorizationCredentials | None = Security(_bearer_scheme),
) -> AuthenticatedAccount:
    """
    FastAPI dependency — resolves the authenticated account from either:
      • X-SEER-API-Key header  (SDK / server-to-server)
      • Authorization: Bearer  (web dashboard sessions)

    Raises HTTP 401 if neither is provided or either is invalid.
    """
    if api_key:
        if len(api_key) < settings.api_key_min_length:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Malformed API key",
            )
        return await _lookup_account_by_api_key(api_key)

    if bearer:
        payload = decode_access_token(bearer.credentials)
        return AuthenticatedAccount(
            account_id=UUID(payload.sub),
            api_key_id=payload.kid,
            tier=payload.tier,
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Provide X-SEER-API-Key header or Bearer token.",
        headers={
            settings.api_key_header: "required",
            "WWW-Authenticate": "Bearer",
        },
    )


# ─── Tier-gated dependency ────────────────────────────────────────────────────

def require_tier(*tiers: Tier):
    """
    Returns a FastAPI dependency that enforces a minimum billing tier.
    Usage:  Depends(require_tier(Tier.GROWTH, Tier.SCALE))
    """
    async def _check(account: AuthenticatedAccount = Depends(get_current_account)) -> AuthenticatedAccount:
        if account.tier not in tiers:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=f"This endpoint requires tier: {' or '.join(t.value for t in tiers)}",
            )
        return account
    return _check
