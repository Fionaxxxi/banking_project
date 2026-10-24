CREATE TABLE IF NOT EXISTS knowledge_m3_artifacts (
 tenant_id TEXT NOT NULL, artifact_id TEXT NOT NULL, actor_id TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN('table_cell','calculation','vision_analysis')),
 sources JSONB NOT NULL, object_key TEXT NOT NULL, object_hash TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'writing' CHECK(state IN('writing','active','deleted')),
 job_id TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(tenant_id,artifact_id), CHECK(jsonb_array_length(sources)>0)
);
CREATE INDEX IF NOT EXISTS knowledge_m3_sources ON knowledge_m3_artifacts USING GIN(sources);
CREATE TABLE IF NOT EXISTS knowledge_vision_policies (
 tenant_id TEXT NOT NULL,kb_id TEXT NOT NULL,remote_allowed BOOLEAN NOT NULL DEFAULT FALSE,
 revision INTEGER NOT NULL DEFAULT 0,updated_by TEXT NOT NULL,updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(tenant_id,kb_id)
);
CREATE TABLE IF NOT EXISTS knowledge_vision_requests (
 tenant_id TEXT NOT NULL,actor_id TEXT NOT NULL,idempotency_key TEXT NOT NULL,request_hash TEXT NOT NULL,
 analysis_id TEXT NOT NULL,job_id TEXT NOT NULL,cache_key TEXT NOT NULL,sources JSONB NOT NULL,
 policy_revision INTEGER NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(tenant_id,actor_id,idempotency_key),UNIQUE(tenant_id,analysis_id)
);
CREATE INDEX IF NOT EXISTS knowledge_vision_cache ON knowledge_vision_requests(tenant_id,actor_id,cache_key);
CREATE TABLE IF NOT EXISTS knowledge_vision_budgets (
 tenant_id TEXT NOT NULL,actor_id TEXT NOT NULL,day DATE NOT NULL,
 reserved_calls INTEGER NOT NULL DEFAULT 0,reserved_output_tokens INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(tenant_id,actor_id,day)
);
CREATE TABLE IF NOT EXISTS knowledge_vision_usage (
 tenant_id TEXT NOT NULL,analysis_id TEXT NOT NULL,pixel_estimate BIGINT NOT NULL,
 output_token_reservation INTEGER NOT NULL,actual_pixels BIGINT,actual_input_tokens BIGINT,actual_output_tokens BIGINT,
 usage_status TEXT NOT NULL DEFAULT 'reserved',backend TEXT NOT NULL,model_id TEXT NOT NULL,
 elapsed_ms DOUBLE PRECISION,error_code TEXT,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(tenant_id,analysis_id)
);
ALTER TABLE knowledge_vision_budgets ADD COLUMN IF NOT EXISTS reserved_pixels BIGINT NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS knowledge_vision_tenant_budgets (
 tenant_id TEXT NOT NULL,day DATE NOT NULL,reserved_calls INTEGER NOT NULL DEFAULT 0,
 reserved_output_tokens BIGINT NOT NULL DEFAULT 0,reserved_pixels BIGINT NOT NULL DEFAULT 0,
 PRIMARY KEY(tenant_id,day)
);
