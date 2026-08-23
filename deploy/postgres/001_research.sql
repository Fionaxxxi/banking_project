CREATE TABLE IF NOT EXISTS research_jobs (
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL DEFAULT 0,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS research_events (
    id BIGSERIAL PRIMARY KEY,
    research_id TEXT NOT NULL REFERENCES research_jobs(id) ON DELETE CASCADE,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_research_events_research_id_id
    ON research_events (research_id, id);
