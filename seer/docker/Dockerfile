# ─── Stage 1: dependency builder ─────────────────────────────────────────────
FROM python:3.12-slim AS builder

WORKDIR /build

# System deps for cryptography and asyncpg
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libffi-dev libssl-dev \
    && rm -rf /var/lib/apt/lists/*

# Install uv for fast dependency resolution
RUN pip install --no-cache-dir uv

COPY pyproject.toml .
RUN uv pip install --system --no-cache ".[dev]" 2>/dev/null || \
    uv pip install --system --no-cache .

# ─── Stage 2: production image ────────────────────────────────────────────────
FROM python:3.12-slim AS production

# Security: run as non-root
RUN groupadd --gid 1001 seer && \
    useradd --uid 1001 --gid seer --shell /bin/bash --create-home seer

WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy application source
COPY api/ ./api/

# Ensure the seer user owns the app directory
RUN chown -R seer:seer /app

USER seer

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

EXPOSE 8000

# Use exec form to ensure signals are handled correctly
CMD ["uvicorn", "api.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "4", \
     "--log-config", "/dev/null", \
     "--access-log"]
