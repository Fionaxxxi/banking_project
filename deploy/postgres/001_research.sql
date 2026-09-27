CREATE TABLE IF NOT EXISTS research_jobs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    status TEXT NOT NULL DEFAULT 'queued',
    version INTEGER NOT NULL DEFAULT 0,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS research_events (
    id BIGSERIAL PRIMARY KEY,
    research_id TEXT NOT NULL REFERENCES research_jobs(id) ON DELETE CASCADE,
    source_key TEXT,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS research_checkpoints (
    id TEXT PRIMARY KEY,
    research_id TEXT NOT NULL REFERENCES research_jobs(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS research_outbox (
    id BIGSERIAL PRIMARY KEY,
    research_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    priority INTEGER NOT NULL DEFAULT 5,
    event_type TEXT NOT NULL,
    payload JSONB NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    claimed_by TEXT,
    claimed_at TIMESTAMPTZ,
    published_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_research_jobs_tenant_status
    ON research_jobs (tenant_id, status);

CREATE INDEX IF NOT EXISTS idx_research_events_research_id_id
    ON research_events (research_id, id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_research_events_source_key
    ON research_events (source_key) WHERE source_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_research_checkpoints_research_id
    ON research_checkpoints (research_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_research_outbox_unpublished
    ON research_outbox (id) WHERE published_at IS NULL;
