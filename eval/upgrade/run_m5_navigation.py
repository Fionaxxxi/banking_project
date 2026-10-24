import json,time,sys,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m5-nav-http','exec'))
from agent.knowledge import wiki_online
from agent.knowledge.runtime import current_manifest
from agent.tools.executor import ToolExecutor
from agent.tools.registry import ToolRegistryAdapter
from toolset.tool_layer.registry import ToolRegistry
out=ROOT/'datasets/m5_acceptance';d=json.loads((out/'live.json').read_text(encoding='utf-8'));run=d['run_id'];checks=[];samples={}
def mark(n,ok):checks.append(dict(name=n,passed=bool(ok)));assert ok,n
ctx=AccessContext(user_id=run+'-alice',tenant_id='default',roles={'admin'},permissions={'*'})
current_access_context.set(ctx)
cat=catalog();registry=ToolRegistry();executor=ToolExecutor(ToolRegistryAdapter(registry),access_context=ctx)
for scope,entry in d['scopes'].items():
    current_manifest.set({'sources':[entry['source']],'expires_at_ms':int(time.time()*1000)+600000})
    p=entry['hits']['items'][0];args={'build_id':entry['build']['build_id'],'page_id':p['page_id']}
    for name in ['wiki_read_page','wiki_read_sources']:
        r=executor.execute(tool_call_id='nav',tool_name=name,arguments=args,trace_id='m5-nav')
        mark(scope+'-'+name+'-never-evidence',r.success and not r.evidence and not r.structured_evidence)
    r=executor.execute(tool_call_id='original',tool_name='wiki_search_evidence',arguments={**args,'query':'Liquidity coverage ratio','top_k':3},trace_id='m5-nav')
    if not r.success:print(json.dumps({'error':r.error_code,'detail':r.error_message}))
    mark(scope+'-wiki-handoff-original',r.success and bool(r.evidence) and all(e.source.document_version_id==entry['source']['document_version_id'] for e in r.evidence) and any('Liquidity' in e.content for e in r.evidence))
    ownflag='KNOWLEDGE_WIKI_'+scope.upper()+'_ONLINE';other='KNOWLEDGE_WIKI_'+('PERSONAL' if scope=='enterprise' else 'ENTERPRISE')+'_ONLINE'
    old=os.environ[ownflag];os.environ[ownflag]='false'
    try:
        result=wiki_online.search(wiki_online.WikiQuery(query='Liquidity'))
        mark(scope+'-independent-rollback',not result['items'] and result['fallback'] and os.environ[other]=='true')
    finally:os.environ[ownflag]=old
    samples[scope]=[]
    for _ in range(10):
        start=time.perf_counter();r=wiki_online.search(wiki_online.WikiQuery(query='LCR'));elapsed=(time.perf_counter()-start)*1000
        samples[scope].append(elapsed)
        assert r['items']
    mark(scope+'-navigation-latency-under-5s',all(0<x<5000 for x in samples[scope]))
    # A missing online projection must fall back to the original; restore the
    # exact immutable revision before leaving this isolated failure injection.
    with cat.transaction() as cur:
        rows=cur.execute('DELETE FROM knowledge_wiki_projection WHERE tenant_id=%s AND build_id=%s RETURNING *',('default',entry['build']['build_id'])).fetchall()
    try:
        result=wiki_online.search(wiki_online.WikiQuery(query='LCR'))
        mark(scope+'-projection-failure-original-fallback',not result['items'] and bool(result['fallback']))
    finally:
        with cat.transaction() as cur:
            for row in rows:cur.execute('INSERT INTO knowledge_wiki_projection(tenant_id,build_id,page_id,page,search_text) VALUES(%s,%s,%s,%s::jsonb,%s)',(row['tenant_id'],row['build_id'],row['page_id'],json.dumps(row['page']),row['search_text']))
    other_source=d['scopes']['personal' if scope=='enterprise' else 'enterprise']['source']
    current_manifest.set({'sources':[other_source],'expires_at_ms':int(time.time()*1000)+60000})
    try:wiki_online.page(wiki_online.WikiPageRequest(**args));raise AssertionError('manifest escape')
    except Exception as exc:mark(scope+'-out-of-selection-page-denied',getattr(exc,'status_code',None)==404)
(out/'navigation.json').write_text(json.dumps(dict(checks=checks,samples_ms=samples),indent=2),encoding='utf-8')
print(json.dumps({'checks':len(checks),'passed':all(c['passed'] for c in checks)}))
