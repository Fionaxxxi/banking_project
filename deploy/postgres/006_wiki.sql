CREATE TABLE IF NOT EXISTS knowledge_wiki_builds (
 tenant_id TEXT NOT NULL, build_id TEXT NOT NULL, actor_id TEXT NOT NULL, kb_id TEXT NOT NULL,
 partition_id TEXT NOT NULL, request_hash TEXT NOT NULL, idempotency_key TEXT NOT NULL,
 input_hash TEXT NOT NULL, manifest JSONB NOT NULL, config JSONB NOT NULL, evidence JSONB NOT NULL,
 status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN('draft','reviewing','published','stale','archived','failed')),
 result JSONB, job_id TEXT NOT NULL, error_code TEXT, review JSONB,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(tenant_id,build_id), UNIQUE(tenant_id,actor_id,idempotency_key)
);
CREATE TABLE IF NOT EXISTS knowledge_wiki_publications (
 tenant_id TEXT NOT NULL, partition_id TEXT NOT NULL, actor_id TEXT NOT NULL, kb_id TEXT NOT NULL,
 generation INTEGER NOT NULL DEFAULT 0, build_id TEXT NOT NULL,
 PRIMARY KEY(tenant_id,partition_id)
);
CREATE TABLE IF NOT EXISTS knowledge_wiki_events (
 id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, build_id TEXT NOT NULL,
 event TEXT NOT NULL, actor_id TEXT NOT NULL, payload JSONB NOT NULL DEFAULT '{}',
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS wiki_manifest_dependencies ON knowledge_wiki_builds USING GIN(manifest);
CREATE TABLE IF NOT EXISTS knowledge_wiki_projection (
 tenant_id TEXT NOT NULL,build_id TEXT NOT NULL,page_id TEXT NOT NULL,
 page JSONB NOT NULL,search_text TEXT NOT NULL,
 PRIMARY KEY(tenant_id,build_id,page_id)
);
CREATE INDEX IF NOT EXISTS wiki_projection_terms ON knowledge_wiki_projection USING GIN(to_tsvector('simple',search_text));
