# SEER — AI Observability, Evaluation & Prescriptive Intelligence

SEER is a single API that **observes**, **evaluates**, and **prescribes** across every layer an AI system touches — from the model call to the network packet to the hardware chip.

Instrument any model provider in one line of code. Get back a quality signal in real time, with zero meaningful latency added to your inference pipeline.

---

## Table of Contents

- [Architecture](#architecture)
- [Endpoints](#endpoints)
- [Quick Start](#quick-start)
- [Python SDK](#python-sdk)
- [Node.js / TypeScript SDK](#nodejs--typescript-sdk)
- [Configuration](#configuration)
- [Docker](#docker)
- [Rate Limits](#rate-limits)
- [Development](#development)

---

## Architecture

```
seer/
├── api/                    # FastAPI application
│   ├── config.py           # Pydantic-settings configuration
│   ├── main.py             # App factory & lifecycle hooks
│   ├── middleware/         # Audit logging, security headers
│   ├── models/             # Request / response Pydantic models
│   ├── routers/            # /observe and /evaluate endpoints
│   ├── security/           # API key auth, rate limiting, HMAC signing
│   └── services/           # Scoring, anomaly detection, storage
├── sdk/
│   ├── python/             # seer-sdk (sync + async)
│   └── node/               # seer-sdk (TypeScript, ESM)
├── tests/                  # pytest test suite
├── docker/                 # Dockerfile, docker-compose, init.sql
├── pyproject.toml
└── .env.example
```

**Infrastructure:**

| Component | Role |
|-----------|------|
| FastAPI | HTTP framework |
| PostgreSQL (TimescaleDB) | Time-series observation storage |
| Redis | Rate limiting + rolling anomaly windows |
| structlog | Structured JSON logging |
| OpenTelemetry | Distributed tracing |

---

## Endpoints

All endpoints live under `/v1` and require an `X-SEER-API-Key` header.

### `POST /v1/observe`

Ingest a single inference observation. SEER scores the call metadata (no raw text required), detects anomalies against a rolling window, and returns a quality signal synchronously in **< 10 ms**.

```json
// Request
{
  "model_provider": "openai",
  "model_id": "gpt-4o",
  "prompt_tokens": 512,
  "completion_tokens": 128,
  "total_tokens": 640,
  "latency_ms": 1240.5,
  "status": "success",
  "estimated_cost_usd": 0.0032,
  "environment": "production"
}

// Response
{
  "ok": true,
  "data": {
    "observation_id": "...",
    "status": "healthy",
    "quality_score": 87.4,
    "anomaly_detected": false,
    "signals": [...]
  }
}
```

### `POST /v1/observe/batch`

Ingest up to 100 observations in a single request — useful for flushing buffered observations from edge nodes.

### `POST /v1/evaluate`

Run semantic evaluation checks on a prompt-completion pair. Unlike `/observe`, this endpoint requires the actual text and returns per-check results with prescriptions.

```json
// Request
{
  "prompt": "What is the capital of France?",
  "completion": "The capital of France is Paris.",
  "checks": ["quality", "relevance", "hallucination"]
}

// Response
{
  "ok": true,
  "data": {
    "evaluation_id": "...",
    "overall_score": 95.0,
    "overall_status": "passed",
    "passed": 3,
    "failed": 0,
    "results": [...],
    "prescriptions": []
  }
}
```

### `GET /health`

Returns service health, uptime, and dependency status (Redis, database).

---

## Quick Start

```bash
# 1. Clone and enter the seer directory
cd seer

# 2. Copy environment config
cp .env.example .env
# Edit .env — at minimum set SEER_SECRET_KEY and SEER_WEBHOOK_SIGNING_SECRET

# 3. Start dependencies
docker compose -f docker/docker-compose.yml up -d postgres redis

# 4. Install the API
pip install -e ".[dev]"

# 5. Run the API
uvicorn api.main:app --reload --port 8000
```

Interactive docs available at `http://localhost:8000/docs`.

---

## Python SDK

### Installation

```bash
pip install seer-sdk   # PyPI (coming soon)
# or from source:
pip install ./sdk/python
```

### Synchronous usage

```python
import seer_sdk as seer

client = seer.SeerClient(api_key="seer_...")

# Observe a model call
result = client.observe(
    model_provider="openai",
    model_id="gpt-4o",
    prompt_tokens=512,
    completion_tokens=128,
    total_tokens=640,
    latency_ms=1240.5,
)
print(result.quality_score, result.status)

# Evaluate a completion
eval_result = client.evaluate(
    prompt="What is the capital of France?",
    completion="The capital of France is Paris.",
    checks=["quality", "relevance", "hallucination"],
)
print(eval_result.overall_score, eval_result.overall_status)
```

### Context-manager tracing

```python
with client.traced("openai", "gpt-4o") as trace:
    response = openai_client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": prompt}],
    )
    trace.set_response(
        prompt_tokens=response.usage.prompt_tokens,
        completion_tokens=response.usage.completion_tokens,
        total_tokens=response.usage.total_tokens,
    )
```

### Async usage

```python
from seer_sdk import AsyncSeerClient

async with AsyncSeerClient(api_key="seer_...") as client:
    result = await client.observe(
        model_provider="anthropic",
        model_id="claude-sonnet-4-6",
        prompt_tokens=300,
        completion_tokens=80,
        total_tokens=380,
        latency_ms=950.0,
    )
```

---

## Node.js / TypeScript SDK

### Installation

```bash
npm install seer-sdk   # npm (coming soon)
# or from source:
cd sdk/node && npm install && npm run build
```

### Usage

```typescript
import { SeerClient } from "seer-sdk";

const client = new SeerClient({ apiKey: "seer_..." });

// Observe
const result = await client.observe({
  model_provider: "openai",
  model_id: "gpt-4o",
  prompt_tokens: 512,
  completion_tokens: 128,
  total_tokens: 640,
  latency_ms: 1240.5,
  status: "success",
});
console.log(result.quality_score, result.isHealthy);

// Trace helper — auto-times the call and sends the observation
const [response, seerResult] = await client.trace(
  { model_provider: "openai", model_id: "gpt-4o" },
  async () => {
    const res = await openai.chat.completions.create({ model: "gpt-4o", messages });
    return {
      result: res,
      tokens: {
        prompt: res.usage.prompt_tokens,
        completion: res.usage.completion_tokens,
        total: res.usage.total_tokens,
      },
      cost: 0.0032,
    };
  },
);

// Evaluate
const evalResult = await client.evaluate({
  prompt: "What is the capital of France?",
  completion: "The capital of France is Paris.",
  checks: ["quality", "relevance", "hallucination"],
});
console.log(evalResult.overall_score, evalResult.passedAll);
```

---

## Configuration

All settings are loaded from environment variables with the `SEER_` prefix (or from a `.env` file).

| Variable | Default | Description |
|---|---|---|
| `SEER_ENV` | `development` | `development` \| `staging` \| `production` |
| `SEER_PORT` | `8000` | HTTP port |
| `SEER_WORKERS` | `1` | Uvicorn worker count (prod: `2 × CPU cores`) |
| `SEER_SECRET_KEY` | *(random)* | Min 64 hex chars in production |
| `SEER_DATABASE_URL` | `postgresql+asyncpg://...` | Async PostgreSQL DSN |
| `SEER_REDIS_URL` | `redis://localhost:6379/0` | Redis connection URL |
| `SEER_STORE_CONTENT` | `false` | Persist raw prompt/completion text (opt-in) |
| `SEER_CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed origins |
| `SEER_ANOMALY_LATENCY_MULTIPLIER` | `3.0` | Flag if latency > N × rolling average |
| `SEER_ANOMALY_SCORE_DROP_THRESHOLD` | `15` | Flag if quality score drops > N points |
| `SEER_ANOMALY_ERROR_RATE_THRESHOLD` | `0.05` | Flag if error rate > 5% |

See `.env.example` for the full reference.

---

## Docker

### Start everything

```bash
docker compose -f docker/docker-compose.yml up -d
```

This starts:
- **seer-api** on `localhost:8000`
- **seer-postgres** (TimescaleDB) on `localhost:5432`
- **seer-redis** on `localhost:6379`

### Stop

```bash
docker compose -f docker/docker-compose.yml down
```

---

## Rate Limits

| Tier | Requests / minute | Requests / day |
|------|------------------:|---------------:|
| Free | 60 | 5,000 |
| Growth | 500 | 100,000 |
| Scale | 5,000 | 10,000,000 |

Rate limit status is returned in response headers:

```
X-RateLimit-Limit-Minute: 60
X-RateLimit-Remaining-Minute: 58
X-RateLimit-Limit-Day: 5000
X-RateLimit-Remaining-Day: 4998
```

---

## Development

### Run tests

```bash
cd seer
pytest                          # all tests
pytest tests/test_observe.py    # single file
pytest --cov=api --cov-report=term-missing
```

### Lint & type-check

```bash
ruff check .
mypy api
```

### Generate a secret key

```bash
openssl rand -hex 64   # SEER_SECRET_KEY
openssl rand -hex 32   # SEER_WEBHOOK_SIGNING_SECRET
```

---

## Security

SEER never stores raw prompt or completion text unless you explicitly opt in (`SEER_STORE_CONTENT=true`). When content storage is disabled, only the SHA-256 hash of the prompt is retained for deduplication.

See [SECURITY.md](../SECURITY.md) for the full responsible disclosure policy.
