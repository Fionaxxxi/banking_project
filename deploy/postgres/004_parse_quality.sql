CREATE TABLE IF NOT EXISTS knowledge_parse_runs (
 tenant_id TEXT NOT NULL, version_id TEXT NOT NULL, run_id TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN('writing','needs_review','accepted','rejected','published','failed')),
 projection_key TEXT NOT NULL, projection_hash TEXT NOT NULL,
 previews JSONB NOT NULL DEFAULT '[]', original_projection_hash TEXT NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(tenant_id,version_id,run_id), FOREIGN KEY(version_id) REFERENCES knowledge_versions(version_id)
);
CREATE TABLE IF NOT EXISTS knowledge_parse_reviews (
 review_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, version_id TEXT NOT NULL, run_id TEXT NOT NULL,
 actor_id TEXT NOT NULL, reason TEXT NOT NULL, decision TEXT NOT NULL,
 original_hash TEXT NOT NULL, reviewed_hash TEXT NOT NULL, changes JSONB NOT NULL,
 reviewed_projection_key TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 UNIQUE(tenant_id,version_id,run_id),
 FOREIGN KEY(tenant_id,version_id,run_id) REFERENCES knowledge_parse_runs(tenant_id,version_id,run_id)
);
