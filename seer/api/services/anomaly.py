"""
SEER API — Anomaly Detection Service
Detects anomalies in the stream of observations for a given account/model.
Uses a rolling window of recent observations (stored in Redis) to compute
baselines, then flags deviations beyond configurable thresholds.

Detection dimensions:
  • Latency spike    — current > N × rolling average
  • Error rate surge — error rate in window > threshold
  • Score drop       — quality score drops > X points below rolling average
  • Cost anomaly     — cost per 1K tokens unusually high
  • Hardware fault   — edge node metrics outside safe operating range
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import redis.asyncio as aioredis

from api.config import get_settings
from api.models.telemetry import ObservationCreate, ObservationStatus

settings = get_settings()

_WINDOW_SIZE = 100           # observations to keep per rolling window
_MIN_WINDOW_FOR_ANOMALY = 5  # don't flag anomalies until we have this many data points


@dataclass
class AnomalyResult:
    detected: bool
    signals: list[str] = field(default_factory=list)
    prescription: str | None = None


async def detect_anomalies(
    obs: ObservationCreate,
    obs_score: float,
    account_id: str,
    redis_client: aioredis.Redis,
) -> AnomalyResult:
    """
    Compare the current observation against the rolling window baseline.
    Updates the rolling window with the new observation after analysis.
    """
    window_key = _window_key(account_id, obs.model_provider, obs.model_id)
    window = await _load_window(redis_client, window_key)

    if len(window) < _MIN_WINDOW_FOR_ANOMALY:
        await _update_window(redis_client, window_key, obs, obs_score)
        return AnomalyResult(detected=False, signals=["insufficient_baseline_data"])

    signals: list[str] = []

    # 1. Latency spike
    avg_latency = sum(e["latency_ms"] for e in window) / len(window)
    if obs.latency_ms > avg_latency * settings.anomaly_latency_multiplier:
        signals.append(
            f"latency_spike: {obs.latency_ms:.0f}ms vs {avg_latency:.0f}ms avg "
            f"({obs.latency_ms/avg_latency:.1f}×)"
        )

    # 2. Error rate
    recent = window[-settings.anomaly_window_minutes:]  # approximate: last N entries
    error_count = sum(1 for e in recent if e["status"] != ObservationStatus.SUCCESS)
    error_rate = error_count / len(recent) if recent else 0
    if error_rate > settings.anomaly_error_rate_threshold:
        signals.append(
            f"elevated_error_rate: {error_rate:.0%} of recent calls failing "
            f"(threshold: {settings.anomaly_error_rate_threshold:.0%})"
        )

    # 3. Quality score drop
    recent_scores = [e["score"] for e in window if e.get("score") is not None]
    if recent_scores:
        avg_score = sum(recent_scores) / len(recent_scores)
        if avg_score - obs_score > settings.anomaly_score_drop_threshold:
            signals.append(
                f"quality_drop: score {obs_score:.1f} vs {avg_score:.1f} avg "
                f"(drop of {avg_score - obs_score:.1f} points)"
            )

    # 4. Cost anomaly
    if obs.estimated_cost_usd and obs.total_tokens:
        cost_per_1k = (obs.estimated_cost_usd / obs.total_tokens) * 1_000
        cost_history = [
            (e["cost"] / e["tokens"]) * 1_000
            for e in window
            if e.get("cost") and e.get("tokens")
        ]
        if cost_history:
            avg_cost_per_1k = sum(cost_history) / len(cost_history)
            if cost_per_1k > avg_cost_per_1k * 3:
                signals.append(
                    f"cost_anomaly: ${cost_per_1k:.4f}/1K tokens vs ${avg_cost_per_1k:.4f} avg"
                )

    # 5. Hardware faults (Kàkàņfò edge nodes)
    if obs.hardware:
        hw = obs.hardware
        if hw.temperature_celsius and hw.temperature_celsius > 85:
            signals.append(
                f"hardware_thermal_warning: {hw.temperature_celsius:.1f}°C "
                f"on node {hw.hardware_id}"
            )
        if hw.gpu_utilisation_pct and hw.gpu_utilisation_pct > 98:
            signals.append(
                f"hardware_saturation: GPU at {hw.gpu_utilisation_pct:.0f}% utilisation "
                f"on node {hw.hardware_id}"
            )
        if hw.memory_used_mb and hw.memory_total_mb:
            mem_pct = (hw.memory_used_mb / hw.memory_total_mb) * 100
            if mem_pct > 92:
                signals.append(
                    f"hardware_memory_pressure: {mem_pct:.0f}% memory used "
                    f"on node {hw.hardware_id}"
                )

    await _update_window(redis_client, window_key, obs, obs_score)

    if not signals:
        return AnomalyResult(detected=False)

    prescription = _derive_prescription(signals)
    return AnomalyResult(detected=True, signals=signals, prescription=prescription)


def _derive_prescription(signals: list[str]) -> str:
    """Return the most actionable prescription for the detected signals."""
    if any("latency_spike" in s for s in signals):
        return (
            "Latency spike detected. Check upstream model provider status page. "
            "Consider enabling fallback routing to an alternative provider or "
            "a cached inference result for this request pattern."
        )
    if any("error_rate" in s for s in signals):
        return (
            "Error rate is above threshold. Inspect error codes in recent observations. "
            "If errors are 429s, implement exponential backoff or switch to a lower-traffic "
            "model endpoint. If 5xx, trigger your provider fallback chain."
        )
    if any("quality_drop" in s for s in signals):
        return (
            "Quality score has dropped significantly below baseline. "
            "Possible causes: model provider update, context window saturation, "
            "or prompt regression. Run /evaluate against recent completions and "
            "compare against your golden reference set."
        )
    if any("cost_anomaly" in s for s in signals):
        return (
            "Cost per token is unusually high. Check whether prompts have grown "
            "significantly in token count, or whether a higher-cost model tier is "
            "being selected unexpectedly. Review your model routing configuration."
        )
    if any("hardware" in s for s in signals):
        return (
            "Edge node hardware anomaly detected. Check thermal management and "
            "memory headroom on the flagged node. Consider offloading to a sibling "
            "node or cloud fallback while the issue is investigated."
        )
    return "Multiple anomaly signals detected. Review the signals list for detail."


def _window_key(account_id: str, provider: str, model_id: str) -> str:
    return f"seer:window:{account_id}:{provider}:{model_id}"


async def _load_window(redis_client: aioredis.Redis, key: str) -> list[dict]:
    raw = await redis_client.get(key)
    if not raw:
        return []
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []


async def _update_window(
    redis_client: aioredis.Redis,
    key: str,
    obs: ObservationCreate,
    score: float,
) -> None:
    window = await _load_window(redis_client, key)
    window.append({
        "latency_ms": obs.latency_ms,
        "status": obs.status.value,
        "score": score,
        "cost": obs.estimated_cost_usd,
        "tokens": obs.total_tokens,
        "ts": int(time.time()),
    })
    # Keep only the last N observations
    if len(window) > _WINDOW_SIZE:
        window = window[-_WINDOW_SIZE:]
    await redis_client.setex(key, 86_400, json.dumps(window))  # 24h TTL
