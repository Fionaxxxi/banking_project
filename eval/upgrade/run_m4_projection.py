"""Final API metadata and real transactional projection corruption/recovery checks."""
from pathlib import Path
import json,time
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-projection-helpers','exec'))
run='m4-20261023-a';out=ROOT/'datasets/m4_acceptance';state=json.loads((out/'real-builds.json').read_text());pub=json.loads((out/'publication.json').read_text());checks=[];enterprise=False;basecall=call
def call(actor,*args,**kwargs):
    if actor=='alice' and enterprise:kwargs['admin']=True
    return basecall(actor,*args,**kwargs)
def mark(name,ok):checks.append(dict(name=name,passed=bool(ok)));assert ok,name
cat=catalog()
for scope,e in state['scopes'].items():
    enterprise=scope=='enterprise';bid=pub['scopes'][scope]['incremental']['build_id'];kb=e['kb']
    expect(scope+'-rebuild-generation',call('alice',f'/wiki/builds/{bid}/projection/rebuild',dict(expected_generation=0)),409)
    expect(scope+'-rebuild-projection',call('alice',f'/wiki/builds/{bid}/projection/rebuild',dict(expected_generation=2)),200)
    r=expect(scope+'-final-page-contract',call('alice',f'/wiki/builds/{bid}'),200)
    page=r['result']['pages'][0]
    mark(scope+'-page-contract-complete',all(k in page for k in ['revision_id','scope','status','model_id','prompt_version','review_status']) and page['scope']==scope and page['revision_id']==bid)
    expect(scope+'-current-original-sources',call('alice',f'/wiki/builds/{bid}/pages/{page["page_id"]}/sources'),200)
    with cat.transaction() as cur:cur.execute('DELETE FROM knowledge_wiki_projection WHERE tenant_id=%s AND build_id=%s AND page_id=%s',('default',bid,page['page_id']))
    expect(scope+'-partial-projection-refused',call('alice',f'/wiki/search?knowledge_base_id={kb}'),409)
    expect(scope+'-recover-partial-projection',call('alice',f'/wiki/builds/{bid}/projection/rebuild',dict(expected_generation=2)),200)
    result=expect(scope+'-recovered-search',call('alice',f'/wiki/search?knowledge_base_id={kb}'),200)
    mark(scope+'-recovered-count',result['count']==len(r['result']['pages']))

# An error halfway through publication must roll back both the pointer and projection.
from agent.knowledge import wiki_service as wiki
from agent.knowledge.wiki_contracts import WikiPublishRequest
ctx=AccessContext(user_id=run+'-alice',tenant_id='default');bid=pub['scopes']['personal']['incremental']['build_id'];new='m4-atomic-failure'
with cat.transaction() as cur:
    cur.execute("INSERT INTO knowledge_wiki_builds(tenant_id,build_id,actor_id,kb_id,partition_id,request_hash,idempotency_key,input_hash,manifest,config,evidence,job_id,status,result,review) SELECT tenant_id,%s,actor_id,kb_id,partition_id,request_hash,%s,input_hash,manifest,config,evidence,job_id,'reviewing',result,review FROM knowledge_wiki_builds WHERE build_id=%s",(new,new,bid))
original=wiki._project
def broken(cur,row):
    first=dict(row,result=dict(row['result'],pages=row['result']['pages'][:1]));original(cur,first)
    raise RuntimeError('Injected projection failure')
wiki._project=broken
try:
    try:wiki.publish(cat,ctx,new,WikiPublishRequest(expected_generation=2))
    except RuntimeError:pass
    else:raise AssertionError('Publication unexpectedly accepted')
finally:wiki._project=original
with cat.transaction() as cur:
    cur.execute('SELECT generation,build_id FROM knowledge_wiki_publications WHERE tenant_id=%s AND actor_id=%s AND kb_id=%s',('default',ctx.user_id,state['scopes']['personal']['kb']));pointer=cur.fetchone()
    cur.execute('SELECT count(*) AS n FROM knowledge_wiki_projection WHERE build_id=%s',(new,));n=cur.fetchone()['n']
    cur.execute('DELETE FROM knowledge_wiki_builds WHERE build_id=%s',(new,))
mark('atomic-publication-pointer-and-projection-rollback',pointer['generation']==2 and pointer['build_id']==bid and n==0)

# A connector/database failure cannot be interpreted as authoritative deletion.
original=wiki.manifest
def unavailable(*args,**kwargs):raise ConnectionError('Injected unavailable catalog')
wiki.manifest=unavailable
with cat.transaction() as cur:cur.execute('SELECT build_id,status FROM knowledge_wiki_builds ORDER BY build_id');before=cur.fetchall()
try:
    try:wiki.reconcile(cat)
    except ConnectionError:pass
    else:raise AssertionError('Expected catalog failure')
finally:wiki.manifest=original
with cat.transaction() as cur:cur.execute('SELECT build_id,status FROM knowledge_wiki_builds ORDER BY build_id');after=cur.fetchall()
mark('partial-sync-unavailable-never-infers-deletion',before==after)
(out/'projection.json').write_text(json.dumps(dict(checks=checks),indent=2))
print(json.dumps(dict(passed=len(checks))))
