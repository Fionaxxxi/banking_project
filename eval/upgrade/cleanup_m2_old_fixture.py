"""Retry physical cleanup for the exact tombstoned initial M2 failed fixture."""
import json,os,sys
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/p) for p in ('agent','data-pipeline','data-persistence','toolset')]
from agent.knowledge.runtime import catalog
from agent.knowledge.jobs import delete
cat=catalog();did='kd-020716e1868345a7870c995469e197df'
with cat.transaction() as cur:
    cur.execute('SELECT d.status,b.name FROM knowledge_documents d JOIN knowledge_bases b ON b.tenant_id=d.tenant_id AND b.kb_id=d.kb_id WHERE d.tenant_id=%s AND d.doc_id=%s',('default',did));row=cur.fetchone()
assert row and row['status']=='deleted' and row['name'].startswith('m2-'), 'Exact isolated tombstone required'
result=delete(SimpleNamespace(tenant_id='default',resource_id=did),os.environ['DATABASE_URL'])
(ROOT/'datasets/m2_acceptance/initial-fixture-cleanup.json').write_text(json.dumps(dict(document_id=did,result=result,checks=[dict(name='initial-failed-fixture-physically-cleaned',passed=result['deleted'] is True)]),indent=2),encoding='utf-8')
print(json.dumps(result))
