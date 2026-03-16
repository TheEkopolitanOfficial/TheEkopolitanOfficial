"""
SEER API — Rate Limiter
Sliding window rate limiting using Redis.
Two windows enforced per API key:
  • Per-minute (RPM) — prevents burst abuse
  • Per-day (RPD)    — enforces daily quota per billing tier

Both limits are checked atomically via a Lua script to avoid race conditions.
A 429 response includes Retry-After and X-RateLimit-* headers so clients
can back off correctly.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import redis.asyncio as aioredis
from fastapi import HTTPException, Request, status

from api.config import Tier, get_settings

settings = get_settings()

# ─── Lua script: atomic sliding-window check + increment ──────────────────────
# Returns a list: [rpm_count, rpm_limit, rpd_count, rpd_limit, blocked_by]
# blocked_by: 0 = not blocked, 1 = RPM exceeded, 2 = RPD exceeded
_RATE_LIMIT_SCRIPT = """
local key_rpm = KEYS[1]
local key_rpd = KEYS[2]
local now_ms  = tonumber(ARGV[1])
local window_rpm_ms = tonumber(ARGV[2])
local window_rpd_ms = tonumber(ARGV[3])
local limit_rpm = tonumber(ARGV[4])
local limit_rpd = tonumber(ARGV[5])

-- Remove expired entries from both windows
redis.call('ZREMRANGEBYSCORE', key_rpm, 0, now_ms - window_rpm_ms)
redis.call('ZREMRANGEBYSCORE', key_rpd, 0, now_ms - window_rpd_ms)

local count_rpm = redis.call('ZCARD', key_rpm)
local count_rpd = redis.call('ZCARD', key_rpd)

if count_rpm >= limit_rpm then
    return {count_rpm, limit_rpm, count_rpd, limit_rpd, 1}
end
if count_rpd >= limit_rpd then
    return {count_rpm, limit_rpm, count_rpd, limit_rpd, 2}
end

-- Add current request to both windows
local member = tostring(now_ms) .. '-' .. math.random(1000000)
redis.call('ZADD', key_rpm, now_ms, member)
redis.call('ZADD', key_rpd, now_ms, member)

-- Set TTL so keys expire automatically (2 × window, conservative)
redis.call('PEXPIRE', key_rpm, window_rpm_ms * 2)
redis.call('PEXPIRE', key_rpd, window_rpd_ms * 2)

return {count_rpm + 1, limit_rpm, count_rpd + 1, limit_rpd, 0}
"""

_WINDOW_RPM_MS = 60 * 1_000       # 1 minute
_WINDOW_RPD_MS = 24 * 60 * 60 * 1_000  # 24 hours


@dataclass
class RateLimitState:
    rpm_used: int
    rpm_limit: int
    rpd_used: int
    rpd_limit: int


class RateLimiter:
    """Async sliding-window rate limiter backed by Redis."""

    def __init__(self, redis_client: aioredis.Redis) -> None:
        self._redis = redis_client
        self._script = self._redis.register_script(_RATE_LIMIT_SCRIPT)

    async def check(self, account_id: str, tier: Tier) -> RateLimitState:
        """
        Check and record a request for the given account.
        Raises HTTP 429 if either limit is exceeded.
        Returns the current rate limit state (used for response headers).
        """
        limits = settings.rate_limits_for_tier(tier)
        rpm_limit = limits["rpm"]
        rpd_limit = limits["rpd"]

        key_rpm = f"seer:rl:{account_id}:rpm"
        key_rpd = f"seer:rl:{account_id}:rpd"
        now_ms = int(time.time() * 1_000)

        result = await self._script(
            keys=[key_rpm, key_rpd],
            args=[now_ms, _WINDOW_RPM_MS, _WINDOW_RPD_MS, rpm_limit, rpd_limit],
        )

        rpm_used, _, rpd_used, _, blocked_by = result

        if blocked_by == 1:
            retry_after = 60  # retry after 1 minute
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded: {rpm_used}/{rpm_limit} requests per minute",
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit-Minute": str(rpm_limit),
                    "X-RateLimit-Remaining-Minute": "0",
                    "X-RateLimit-Limit-Day": str(rpd_limit),
                    "X-RateLimit-Remaining-Day": str(max(0, rpd_limit - rpd_used)),
                },
            )

        if blocked_by == 2:
            retry_after = _seconds_until_midnight()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily quota exceeded: {rpd_used}/{rpd_limit} requests per day",
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit-Day": str(rpd_limit),
                    "X-RateLimit-Remaining-Day": "0",
                },
            )

        return RateLimitState(
            rpm_used=rpm_used,
            rpm_limit=rpm_limit,
            rpd_used=rpd_used,
            rpd_limit=rpd_limit,
        )


def _seconds_until_midnight() -> int:
    """Returns seconds remaining until UTC midnight (for Retry-After header)."""
    now = time.time()
    midnight = (now // 86_400 + 1) * 86_400
    return int(midnight - now)


# ─── FastAPI dependency ────────────────────────────────────────────────────────

async def get_rate_limiter(request: Request) -> RateLimiter:
    """FastAPI dependency that returns the app-scoped RateLimiter."""
    return request.app.state.rate_limiter
