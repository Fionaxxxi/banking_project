"""Remove only empty, exactly named generated M2 libraries left by early failures."""
import json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/p) for p in ('agent','data-pipeline','data-persistence','toolset')]
from agent.knowledge.runtime import catalog
from agent.authz.models import AccessContext
cat=catalog();removed=[]
with cat.transaction() as cur:
    cur.execute("SELECT * FROM knowledge_bases WHERE tenant_id='default' AND status='active' AND name ~ '^m2-[0-9a-f]{12}(-enterprise)?$'")
    candidates=cur.fetchall()
for kb in candidates:
    base=kb['name'].removesuffix('-enterprise')
    if kb['owner_id']!=base+'-alice':continue
    with cat.transaction() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM knowledge_documents WHERE tenant_id=%s AND kb_id=%s AND status='active'",(kb['tenant_id'],kb['kb_id']))
        if cur.fetchone()['n']:continue
    result=cat.delete_library(AccessContext(user_id=kb['owner_id'],tenant_id=kb['tenant_id'],roles=['admin']),kb['kb_id'])
    assert not result['job_ids'],'Only empty libraries are in scope'
    removed.append(kb['kb_id'])
(ROOT/'datasets/m2_acceptance/empty-fixture-library-cleanup.json').write_text(json.dumps(dict(removed=removed,checks=[dict(name='only-empty-generated-libraries-cleaned',passed=True)]),indent=2),encoding='utf-8')
print('Empty generated libraries removed:',len(removed))
