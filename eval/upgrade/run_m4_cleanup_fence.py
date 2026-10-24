"""Real source deletion must wait for a rebuild's source fence, then purge it."""
from pathlib import Path
import json,threading,time
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-fence-helpers','exec'))
run='m4-fence-20261023';checks=[];cat=catalog();ctx=AccessContext(user_id=run+'-alice',tenant_id='default')
from agent.knowledge import wiki_service as wiki
from pipeline.wiki.compiler import compile_pages
from agent.knowledge.wiki_contracts import WikiPublishRequest
text='Harbor Bank reported revenue of USD 80 million in 2024.'
kid=expect('fence-create',call('alice','/knowledge/libraries',dict(name=run,idempotency_key=run)),201)['knowledge_base_id']
u=expect('fence-upload',upload(kid,'fence',('# Harbor Bank\n\n'+text+'\n').encode(),filename='fence.md'),202);wait_job(u['job_id'])
_,sources=wiki.manifest(cat,ctx,kid);ev=wiki.evidence(cat,ctx,sources);eid=next(k for k,v in ev.items() if text in v['text'])
config=dict(scope='personal',model_id='manual-gold-fixture',prompt_version='fixture',compiler_hash='fixture')
c=dict(page_type='entity',name='Harbor Bank',qualifier='2024',aliases=[],evidence_id=eid,support_quote=text)
result=compile_pages([c],ev,config);bid='m4-fence-build';partition='m4-fence-partition'
with cat.transaction() as cur:
    cur.execute("INSERT INTO knowledge_wiki_builds(tenant_id,build_id,actor_id,kb_id,partition_id,request_hash,idempotency_key,input_hash,manifest,config,evidence,job_id,status,result,review) VALUES('default',%s,%s,%s,%s,'fixture','fixture',%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,'published',%s::jsonb,'{}')",(bid,ctx.user_id,kid,partition,'0'*64,json.dumps(sources),json.dumps(config),json.dumps(ev),u['job_id'],json.dumps(result)))
    cur.execute("INSERT INTO knowledge_wiki_publications VALUES('default',%s,%s,%s,1,%s)",(partition,ctx.user_id,kid,bid));wiki._project(cur,dict(tenant_id='default',build_id=bid,result=result))
entered=threading.Event();release=threading.Event();original=wiki._project
def blocked(cur,row):
    entered.set();assert release.wait(10);return original(cur,row)
wiki._project=blocked
try:
    with ThreadPoolExecutor(2) as pool:
        rebuilding=pool.submit(wiki.rebuild_projection,cat,ctx,bid,WikiPublishRequest(expected_generation=1))
        assert entered.wait(10)
        deletion=pool.submit(cat.delete,ctx,u['document_id'])
        time.sleep(.2);assert not deletion.done();checks.append(dict(name='delete-blocked-by-rebuild-source-fence',passed=True))
        release.set();rebuilding.result(timeout=15);d=deletion.result(timeout=15)
finally:release.set();wiki._project=original
wait_job(d['job_id'])
with cat.transaction() as cur:
    cur.execute('SELECT result,evidence,status FROM knowledge_wiki_builds WHERE build_id=%s',(bid,));row=cur.fetchone()
    cur.execute('SELECT count(*) AS n FROM knowledge_wiki_projection WHERE build_id=%s',(bid,));n=cur.fetchone()['n']
assert row['result'] is None and row['evidence']=={} and row['status']=='stale' and n==0
checks.append(dict(name='delete-after-rebuild-purges-all-late-derived-text',passed=True))
expect('fence-delete-library',call('alice','/knowledge/libraries/'+kid,method='DELETE'),202)
(ROOT/'datasets/m4_acceptance/cleanup-fence.json').write_text(json.dumps(dict(checks=checks,fixture='Manual exact gold; no model calls or quality sample claimed.'),indent=2))
print(json.dumps(dict(passed=len(checks))))
