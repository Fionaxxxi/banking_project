"""Remove only today's byte-verified synthetic Cobalt attachment left by a timeout."""
import hashlib
import json
import os
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from agent.authz.models import AccessContext
from agent.knowledge.runtime import catalog

expected=hashlib.sha256(b'# Cobalt Financial Group\n\nCobalt Financial Group reported total revenue of USD 824 million in fiscal 2025. Net income was USD 317 million.\n').hexdigest()
with psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row) as conn:
    items=conn.execute("""SELECT k.tenant_id,k.kb_id,k.owner_id FROM knowledge_bases k
      JOIN knowledge_documents d USING(tenant_id,kb_id)
      WHERE k.scope='attachment' AND k.status='active' AND d.status='active'
      AND k.created_at >= '2026-10-22T00:00:00+08:00' AND d.title IN ('cobalt','cobalt.md')
      AND NOT EXISTS(SELECT 1 FROM knowledge_documents other WHERE other.tenant_id=k.tenant_id AND other.kb_id=k.kb_id AND other.doc_id<>d.doc_id)
      AND EXISTS(SELECT 1 FROM knowledge_versions v WHERE v.tenant_id=d.tenant_id AND v.doc_id=d.doc_id AND v.content_hash=%s)
      AND NOT EXISTS(SELECT 1 FROM knowledge_versions v WHERE v.tenant_id=d.tenant_id AND v.doc_id=d.doc_id AND v.content_hash<>%s)""",(expected,expected)).fetchall()
results=[]
for item in items:
    context=AccessContext(user_id=item['owner_id'],tenant_id=item['tenant_id'],roles={'analyst'})
    result=catalog().delete_library(context,item['kb_id'])
    results.append(dict(knowledge_base_id=item['kb_id'],result=result))
out=Path('/app/datasets/m1_acceptance/browser-timeout-cleanup.json')
out.write_text(json.dumps(dict(expected_content_hash=expected,cleaned=results),indent=2))
print('Verified synthetic timeout libraries tombstoned:',len(results))
