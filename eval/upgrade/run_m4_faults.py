"""Real PostgreSQL fences/state transitions, injected provider faults; zero model calls."""
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from agent.knowledge.runtime import catalog
from agent.knowledge import wiki_service as wiki,wiki_backend
from agent.authz.models import AccessContext
ROOT=Path(__file__).resolve().parents[2];out=ROOT/'datasets/m4_acceptance'
state=json.loads((out/'publication.json').read_text());cat=catalog();checks=[];details=[]
bid=json.loads((out/'automatic-event.json').read_text())['draft']['build_id']
ctx=AccessContext(user_id='m4-20261023-a-alice',tenant_id='default')
base=wiki.get(cat,ctx,bid)
with cat.transaction() as cur:
    cur.execute('SELECT * FROM knowledge_wiki_publications WHERE tenant_id=%s AND actor_id=%s',('default',ctx.user_id));before=cur.fetchall()
original=wiki_backend.propose
def mark(name,ok):checks.append(dict(name=name,passed=bool(ok)));assert ok,name
for mode in ['stale_worker','cancelled','provider_error','malformed_json','unsupported_claim','source_changed']:
    new='fault-'+uuid4().hex;jid='job-'+uuid4().hex;payload=dict(user_id=ctx.user_id,roles=[],build_id=new)
    with cat.transaction() as cur:
        cur.execute("INSERT INTO platform_jobs(id,tenant_id,job_type,resource_id,payload,status,worker_id,version,idempotency_key,max_attempts) VALUES(%s,'default','knowledge_wiki_build',%s,%s::jsonb,'running','m4-fault',7,%s,1)",(jid,new,json.dumps(payload),new))
        if mode=='cancelled':cur.execute('UPDATE platform_jobs SET cancel_requested=TRUE WHERE id=%s',(jid,))
        cur.execute("INSERT INTO knowledge_wiki_builds(tenant_id,build_id,actor_id,kb_id,partition_id,request_hash,idempotency_key,input_hash,manifest,config,evidence,job_id) SELECT tenant_id,%s,actor_id,kb_id,%s,request_hash,%s,input_hash,manifest,config,evidence,%s FROM knowledge_wiki_builds WHERE tenant_id='default' AND build_id=%s",(new,new,new,jid,bid))
    job=SimpleNamespace(id=jid,tenant_id='default',resource_id=new,payload=payload,worker_id='m4-fault',version=6 if mode=='stale_worker' else 7)
    called=[];changed=None
    def fake(*args):
        global changed
        called.append(True)
        if mode=='provider_error':raise ValueError('wiki_provider_error')
        if mode=='malformed_json':return 'not json',dict(provider_calls=1)
        if mode=='source_changed':
            changed=base['manifest'][0]['document_version_id']
            with cat.transaction() as cur:cur.execute("UPDATE knowledge_versions SET status='stale' WHERE version_id=%s",(changed,))
        eid=next(iter(base['evidence']));ev=base['evidence'][eid]
        if mode=='unsupported_claim':quote='Invented Bank reported revenue USD 999 billion.';name='Invented Bank'
        else:quote=ev['text'];name=quote.split('\n')[0].lstrip('# ')
        return json.dumps(dict(candidates=[dict(page_type='entity',name=name[:120],qualifier='',aliases=[],evidence_id=eid,support_quote=quote[:1500])])),dict(provider_calls=1)
    wiki_backend.propose=fake
    try:
        try:wiki.run(job,cat.dsn)
        except Exception:pass
        else:raise AssertionError(mode+' unexpectedly accepted')
    finally:
        wiki_backend.propose=original
        if changed:
            with cat.transaction() as cur:cur.execute("UPDATE knowledge_versions SET status='active' WHERE version_id=%s",(changed,))
    with cat.transaction() as cur:
        cur.execute('SELECT status,error_code,result FROM knowledge_wiki_builds WHERE build_id=%s',(new,));row=cur.fetchone()
    mark(mode+'-no-publication',row['status']==('draft' if mode in {'stale_worker','cancelled'} else 'failed') and row['result'] is None)
    if mode in {'stale_worker','cancelled'}:mark(mode+'-no-provider',not called)
    details.append(dict(mode=mode,state=row,provider_called=bool(called)))
    with cat.transaction() as cur:
        cur.execute('DELETE FROM knowledge_wiki_builds WHERE build_id=%s',(new,));cur.execute('DELETE FROM platform_jobs WHERE id=%s',(jid,))
with cat.transaction() as cur:
    cur.execute('SELECT * FROM knowledge_wiki_publications WHERE tenant_id=%s AND actor_id=%s',('default',ctx.user_id));after=cur.fetchall()
mark('failed-builds-preserve-active-pointers',before==after)
(out/'faults-v2.json').write_text(json.dumps(dict(checks=checks,details=details,real_model_calls=0),indent=2))
print(json.dumps(dict(passed=len(checks))))
