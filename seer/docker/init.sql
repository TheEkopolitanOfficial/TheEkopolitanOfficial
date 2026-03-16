-- SEER Database Schema
-- TimescaleDB is used for observation data (time-series hypertable)

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- ── Accounts ────────────────────────────────────────────────────────────────
CREATE TABLE accounts (
    id            UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name          TEXT NOT NULL,
    tier          TEXT NOT NULL DEFAULT 'free' CHECK (tier IN ('free', 'growth', 'scale')),
    store_content BOOLEAN NOT NULL DEFAULT false,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── API Keys ─────────────────────────────────────────────────────────────────
CREATE TABLE api_keys (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    account_id  UUID NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    key_hash    TEXT NOT NULL UNIQUE,  -- SHA-256 of raw key; raw key never stored
    name        TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_used_at TIMESTAMPTZ,
    revoked_at  TIMESTAMPTZ,
    expires_at  TIMESTAMPTZ
);
CREATE INDEX idx_api_keys_hash ON api_keys(key_hash) WHERE revoked_at IS NULL;

-- ── Observations ─────────────────────────────────────────────────────────────
CREATE TABLE observations (
    id                   UUID NOT NULL DEFAULT uuid_generate_v4(),
    account_id           UUID NOT NULL,
    client_request_id    TEXT,
    model_provider       TEXT NOT NULL,
    model_id             TEXT NOT NULL,
    task_type            TEXT,
    prompt_tokens        INTEGER NOT NULL,
    completion_tokens    INTEGER NOT NULL,
    total_tokens         INTEGER NOT NULL,
    prompt_hash          TEXT,
    latency_ms           DOUBLE PRECISION NOT NULL,
    time_to_first_token_ms DOUBLE PRECISION,
    estimated_cost_usd   DOUBLE PRECISION,
    status               TEXT NOT NULL,
    http_status_code     INTEGER,
    error_code           TEXT,
    error_message        TEXT,
    agent_id             TEXT,
    chain_id             TEXT,
    chain_step           INTEGER,
    environment          TEXT,
    region               TEXT,
    tags                 JSONB,
    quality_score        DOUBLE PRECISION,
    anomaly_detected     BOOLEAN NOT NULL DEFAULT false,
    anomaly_signals      JSONB,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id, created_at)
);

-- Convert to TimescaleDB hypertable for efficient time-series queries
SELECT create_hypertable('observations', 'created_at', chunk_time_interval => INTERVAL '1 day');

CREATE INDEX idx_obs_account_created ON observations(account_id, created_at DESC);
CREATE INDEX idx_obs_model ON observations(account_id, model_provider, model_id, created_at DESC);
CREATE INDEX idx_obs_chain ON observations(chain_id, chain_step) WHERE chain_id IS NOT NULL;
CREATE INDEX idx_obs_anomaly ON observations(account_id, created_at DESC) WHERE anomaly_detected = true;

-- ── Evaluations ───────────────────────────────────────────────────────────────
CREATE TABLE evaluations (
    id                UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    account_id        UUID NOT NULL,
    observation_id    UUID,
    overall_score     DOUBLE PRECISION NOT NULL,
    overall_status    TEXT NOT NULL,
    passed_checks     INTEGER NOT NULL,
    failed_checks     INTEGER NOT NULL,
    warning_checks    INTEGER NOT NULL,
    results_json      JSONB NOT NULL,
    prescriptions_json JSONB NOT NULL,
    model_provider    TEXT,
    model_id          TEXT,
    processing_ms     DOUBLE PRECISION,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_eval_account ON evaluations(account_id, created_at DESC);
CREATE INDEX idx_eval_observation ON evaluations(observation_id) WHERE observation_id IS NOT NULL;

-- ── Seed: development account ─────────────────────────────────────────────────
INSERT INTO accounts (id, name, tier, store_content)
VALUES ('00000000-0000-0000-0000-000000000001', 'Development Account', 'scale', true);

-- Dev API key hash is SHA-256 of empty string (placeholder for testing)
INSERT INTO api_keys (account_id, key_hash, name)
VALUES (
    '00000000-0000-0000-0000-000000000001',
    'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    'Development Key'
);
