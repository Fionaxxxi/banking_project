CREATE TABLE IF NOT EXISTS knowledge_bases (
 tenant_id TEXT NOT NULL, kb_id TEXT NOT NULL, scope TEXT NOT NULL CHECK(scope IN('enterprise','personal','attachment')),
 owner_id TEXT NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active' CHECK(status IN('active','deleted')),
 revision INTEGER NOT NULL DEFAULT 1, context_id TEXT, expires_at_ms BIGINT,
 quota_bytes BIGINT NOT NULL DEFAULT 104857600, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(tenant_id,kb_id), CHECK((scope='attachment' AND context_id IS NOT NULL AND expires_at_ms IS NOT NULL) OR (scope<>'attachment' AND context_id IS NULL AND expires_at_ms IS NULL))
);
CREATE TABLE IF NOT EXISTS knowledge_documents (
 tenant_id TEXT NOT NULL, doc_id TEXT NOT NULL, kb_id TEXT NOT NULL, title TEXT NOT NULL,
 active_version INTEGER NOT NULL DEFAULT 0, next_version INTEGER NOT NULL DEFAULT 1,
 status TEXT NOT NULL DEFAULT 'active' CHECK(status IN('active','deleted')), legacy BOOLEAN NOT NULL DEFAULT FALSE,
 legacy_source_version INTEGER,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(tenant_id,doc_id),
 FOREIGN KEY(tenant_id,kb_id) REFERENCES knowledge_bases(tenant_id,kb_id)
);
CREATE TABLE IF NOT EXISTS knowledge_versions (
 tenant_id TEXT NOT NULL, doc_id TEXT NOT NULL, version INTEGER NOT NULL, version_id TEXT NOT NULL UNIQUE,
 expected_version INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'uploaded', content_hash TEXT NOT NULL CHECK(length(content_hash)=64),
 filename TEXT NOT NULL, mime_type TEXT NOT NULL, size_bytes BIGINT NOT NULL, object_key TEXT NOT NULL UNIQUE,
 projection_key TEXT, projection_hash TEXT, parse_run_id TEXT, collection_name TEXT, lexical_key TEXT,
 embedding_model TEXT, embedding_fingerprint TEXT, dimension INTEGER, manifest_id TEXT, chunk_count INTEGER NOT NULL DEFAULT 0,
 job_id TEXT, error_code TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(tenant_id,doc_id,version), FOREIGN KEY(tenant_id,doc_id) REFERENCES knowledge_documents(tenant_id,doc_id),
 CHECK(status IN('uploaded','validating','parsing','quality_review','chunking','indexing','ready','active','needs_review','failed','cancelled','stale','deleted'))
);
CREATE TABLE IF NOT EXISTS knowledge_operations (
 tenant_id TEXT NOT NULL, actor_id TEXT NOT NULL, operation TEXT NOT NULL, idempotency_key TEXT NOT NULL,
 request_hash TEXT NOT NULL, result JSONB NOT NULL,
 PRIMARY KEY(tenant_id,actor_id,operation,idempotency_key)
);
CREATE TABLE IF NOT EXISTS knowledge_artifacts (
 tenant_id TEXT NOT NULL, artifact_id TEXT NOT NULL, actor_id TEXT NOT NULL, session_id TEXT NOT NULL DEFAULT '',
 kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active', sources JSONB NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(tenant_id,artifact_id), CHECK(jsonb_array_length(sources)>0)
);
CREATE INDEX IF NOT EXISTS knowledge_artifact_session ON knowledge_artifacts(tenant_id,actor_id,session_id);
CREATE TABLE IF NOT EXISTS knowledge_manifest_events (
 id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, doc_id TEXT NOT NULL, version_id TEXT NOT NULL,
 event TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS knowledge_index_attempts (
 tenant_id TEXT NOT NULL, version_id TEXT NOT NULL, manifest_id TEXT NOT NULL PRIMARY KEY,
 collection_name TEXT NOT NULL, projection_key TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS knowledge_attachment_contexts (
 tenant_id TEXT NOT NULL, context_id TEXT NOT NULL, owner_id TEXT NOT NULL, expires_at_ms BIGINT NOT NULL,
 PRIMARY KEY(tenant_id,context_id)
);
CREATE TABLE IF NOT EXISTS knowledge_document_acl (
 tenant_id TEXT NOT NULL, doc_id TEXT NOT NULL, subject_type TEXT NOT NULL CHECK(subject_type IN('all','user','department')),
 subject_id TEXT NOT NULL, PRIMARY KEY(tenant_id,doc_id,subject_type,subject_id),
 FOREIGN KEY(tenant_id,doc_id) REFERENCES knowledge_documents(tenant_id,doc_id)
);
CREATE TABLE IF NOT EXISTS knowledge_object_receipts (
 object_key TEXT PRIMARY KEY, tenant_id TEXT NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
