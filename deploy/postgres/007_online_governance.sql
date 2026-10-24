CREATE TABLE IF NOT EXISTS knowledge_memory_sessions (
 tenant_id TEXT NOT NULL,actor_id TEXT NOT NULL,session_id TEXT NOT NULL,
 epoch INTEGER NOT NULL DEFAULT 0,floor_id BIGINT NOT NULL DEFAULT 0,
 PRIMARY KEY(tenant_id,actor_id,session_id)
);
CREATE TABLE IF NOT EXISTS knowledge_memory_snapshots (
 tenant_id TEXT NOT NULL,actor_id TEXT NOT NULL,session_id TEXT NOT NULL,
 revision TEXT NOT NULL,epoch INTEGER NOT NULL,summary TEXT NOT NULL,sources JSONB NOT NULL,
 PRIMARY KEY(tenant_id,actor_id,session_id)
);
CREATE TABLE IF NOT EXISTS knowledge_memory_items (
 tenant_id TEXT NOT NULL,item_id TEXT NOT NULL,actor_id TEXT NOT NULL,session_id TEXT NOT NULL,
 category TEXT NOT NULL CHECK(category IN('preference','goal','user_statement','source_fact')),
 content TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'proposed' CHECK(status IN('proposed','confirmed','revoked')),
 revision TEXT NOT NULL,epoch INTEGER NOT NULL,sources JSONB NOT NULL,trace_id TEXT,record_hash TEXT,
 expires_at_ms BIGINT NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(tenant_id,item_id)
);
CREATE TABLE IF NOT EXISTS knowledge_research_limits (
 tenant_id TEXT NOT NULL,research_id TEXT NOT NULL,approved JSONB NOT NULL,used JSONB NOT NULL DEFAULT '{}',
 PRIMARY KEY(tenant_id,research_id)
);
