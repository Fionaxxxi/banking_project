"""Reviewed real drafts: publication, lookup, immutable reuse and incremental invalidation."""
from pathlib import Path
import json,time,hashlib
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-http-helpers','exec'))
run='m4-20261023-a';out=ROOT/'datasets/m4_acceptance';statepath=out/'real-builds.json';state=json.loads(statepath.read_text());reviews=json.loads((out/'semantic_reviews.json').read_text())
reportpath=out/'publication.json';report=json.loads(reportpath.read_text()) if reportpath.exists() else dict(checks=[],scopes={});checks=report['checks']
basecall=call;enterprise=False
def call(actor,*args,**kwargs):
    if actor=='alice' and enterprise:kwargs['admin']=True
    return basecall(actor,*args,**kwargs)
def save():reportpath.write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
def mark(name,ok):checks.append(dict(name=name,passed=bool(ok)));save();assert ok,name
for scope,e in state['scopes'].items():
    enterprise=scope=='enterprise';r=report['scopes'].setdefault(scope,{});kb=e['kb'];d=e['draft'];bid=d['build_id']
    assert reviews[scope]['passed'] and reviews[scope]['draft_sha256']==hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()
    if 'published' not in r:
        expect(scope+'-approve',call('alice',f'/wiki/builds/{bid}/review',dict(expected_input_hash=d['input_hash'],decision='approve',reason=reviews[scope]['rationale'])),200)
        r['published']=expect(scope+'-publish',call('alice',f'/wiki/builds/{bid}/publish',dict(expected_generation=0)),200);save()
        expect(scope+'-publish-again-conflict',call('alice',f'/wiki/builds/{bid}/publish',dict(expected_generation=0)),409)
    if 'reuse_ms' not in r:
        started=time.perf_counter();reused=expect(scope+'-reuse',call('alice','/wiki/builds',dict(knowledge_base_id=kb,idempotency_key=scope+'-reuse',remote_processing_allowed=True)),202);r['reuse_ms']=round((time.perf_counter()-started)*1000,2)
        mark(scope+'-no-model-unchanged-input',reused['reused'] and reused['build_id']==bid and r['reuse_ms']<=5000)
        started=time.perf_counter();hits=expect(scope+'-alias-search',call('alice',f'/wiki/search?knowledge_base_id={kb}&query=LCR'),200);r['search_ms']=round((time.perf_counter()-started)*1000,2)
        mark(scope+'-alias-correct-source',hits['count']==1 and hits['items'][0]['title']=='Liquidity coverage ratio' and not hits['citation_authority'] and r['search_ms']<=5000)
        expect(scope+'-no-foreign-build-leak',call('bob',f'/wiki/builds/{bid}'),404)
        save()
    if 'added' not in r:
        content=b'# Meridian Bank US\n\nMeridian Bank US is a fictional financial institution in the United States. In 2024 Meridian Bank US reported revenue of USD 90 million.\n'
        r['added']=expect(scope+'-add-source',upload(kb,scope+'-added',content,filename='bank-us.md'),202);save()
    wait_job(r['added']['job_id'])
    expect(scope+'-old-build-blocked-after-addition',call('alice',f'/wiki/builds/{bid}'),409)
    if 'incremental' not in r:
        from agent.knowledge.wiki_service import reconcile
        reconcile(catalog())
        with catalog().transaction() as cur:
            cur.execute('SELECT build_id,job_id FROM knowledge_wiki_builds WHERE tenant_id=%s AND actor_id=%s AND kb_id=%s AND build_id<>%s ORDER BY created_at DESC LIMIT 1',('default',run+'-alice',kb,bid));entry=cur.fetchone()
        assert entry and entry['build_id']!=e['superseded_drafts'][0]['build_id']
        r['incremental']=entry;save()
    wait_job(r['incremental']['job_id'])
    r['incremental_draft']=expect(scope+'-incremental-draft',call('alice','/wiki/builds/'+r['incremental']['build_id']),200)
    result=r['incremental_draft']['result']
    mark(scope+'-unchanged-pages-reused',len(result['reused_page_hashes'])>=len(d['result']['pages'])-1 and result['reused_candidates']>0 and result['generated_candidates']>0)
    mark(scope+'-separate-source-dependencies',all(s['source_scope']==scope and s['knowledge_base_id']==kb for p in result['pages'] for s in p['source_dependencies']))
    mark(scope+'-new-revision-not-auto-published',r['incremental_draft']['status']=='reviewing')
    save();print(scope,'published, reused, incremental awaiting review',flush=True)
print('Incremental pages require delegated review; prior snapshots retained.',flush=True)
