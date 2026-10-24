import json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m6-cleanup-http','exec'))
from agent.knowledge import wiki_service,memory_v5
from agent.knowledge.runtime import current_manifest
out=ROOT/'datasets/m6_acceptance';state=json.loads((out/'live.json').read_text(encoding='utf-8'));run=state['run_id'];checks=[]
for scope,e in state['scopes'].items():
    r=expect(scope+'-delete-only-isolated-library',call('alice','/knowledge/libraries/'+e['kb'],method='DELETE',admin=scope=='enterprise'),202)
    for jid in r['job_ids']:wait_job(jid)
    expect(scope+'-isolated-library-not-readable',call('alice','/knowledge/libraries/'+e['kb']+'/documents'),404)
visual=out/'visual.json'
if visual.exists():
    v=json.loads(visual.read_text(encoding='utf-8'))
    if v.get('kb') and v['kb'] not in {e['kb'] for e in state['scopes'].values()}:
        r=expect('separate-visual-library-delete',call('alice','/knowledge/libraries/'+v['kb'],method='DELETE'),202)
        for jid in r['job_ids']:wait_job(jid)
        expect('separate-visual-library-not-readable',call('alice','/knowledge/libraries/'+v['kb']+'/documents'),404)
cat=catalog();wiki_service.reconcile(cat)
kids=[e['kb'] for e in state['scopes'].values()]
with cat.transaction() as cur:
    rows=cur.execute('SELECT status,result,evidence,review FROM knowledge_wiki_builds WHERE kb_id=ANY(%s)',(kids,)).fetchall()
    assert rows and all(r['status']=='stale' and r['result'] is None and r['evidence']=={} and r['review'] is None for r in rows)
    remains=cur.execute('SELECT count(*) AS n FROM knowledge_wiki_projection p JOIN knowledge_wiki_builds b USING(tenant_id,build_id) WHERE b.kb_id=ANY(%s)',(kids,)).fetchone()['n'];assert remains==0
    facts=cur.execute("SELECT content,status FROM knowledge_memory_items WHERE tenant_id='default' AND actor_id=%s AND category='source_fact'",(run+'-alice',)).fetchall()
    assert facts and all(r['status']=='revoked' and r['content']=='' for r in facts)
checks.extend([dict(name='derived-wiki-payload-and-projection-erased',passed=True),dict(name='source-fact-content-erased-after-delete',passed=True)])
ctx=AccessContext(user_id=run+'-alice',tenant_id='default');current_access_context.set(ctx)
for scope,e in state['scopes'].items():
    current_manifest.set({'sources':[e['source']],'expires_at_ms':int(time.time()*1000)+60000})
    try:
        from agent.knowledge.runtime import check
        check();raise AssertionError('deleted original remained readable')
    except Exception as exc:assert getattr(exc,'status_code',None) in {403,404,409}
    checks.append(dict(name=scope+'-deleted-manifest-denied',passed=True))
(out/'cleanup.json').write_text(json.dumps(dict(checks=checks,purged_wiki_builds=len(rows),cleanup_errors=[]),indent=2),encoding='utf-8')
print(json.dumps({'checks':len(checks),'purged_builds':len(rows),'passed':True}))
