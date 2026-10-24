"""Final explicit review, publication CAS, quotas, ACL and deletion checks."""
from pathlib import Path
import json,time,hashlib
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-final-helpers','exec'))
run='m4-20261023-a';out=ROOT/'datasets/m4_acceptance';state=json.loads((out/'real-builds.json').read_text());pub=json.loads((out/'publication.json').read_text());reviews=json.loads((out/'semantic_reviews.json').read_text());checks=[];details={};enterprise=False;basecall=call
def call(actor,*args,**kwargs):
    if actor=='alice' and enterprise:kwargs['admin']=True
    return basecall(actor,*args,**kwargs)
def mark(name,ok):checks.append(dict(name=name,passed=bool(ok)));assert ok,name
cat=catalog()
try:
    for scope,e in state['scopes'].items():
        enterprise=scope=='enterprise';kid=e['kb'];d=pub['scopes'][scope]['incremental_draft'];bid=d['build_id'];v=reviews[scope+'-incremental']
        assert v['passed'] and v['draft_sha256']==hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()
        expect(scope+'-review-hash-CAS',call('alice',f'/wiki/builds/{bid}/review',dict(expected_input_hash='0'*64,decision='approve',reason='Wrong hash must not be approved')),409)
        expect(scope+'-incremental-approve',call('alice',f'/wiki/builds/{bid}/review',dict(expected_input_hash=d['input_hash'],decision='approve',reason=v['rationale'])),200)
        expect(scope+'-generation-CAS',call('alice',f'/wiki/builds/{bid}/publish',dict(expected_generation=0)),409)
        expect(scope+'-incremental-publish',call('alice',f'/wiki/builds/{bid}/publish',dict(expected_generation=1)),200)
        hits=expect(scope+'-published-index',call('alice',f'/wiki/search?knowledge_base_id={kid}'),200)
        mark(scope+'-complete-active-index',hits['count']==len(d['result']['pages']))
        with cat.transaction() as cur:
            cur.execute('SELECT result,status FROM knowledge_wiki_builds WHERE build_id=%s',(e['draft']['build_id'],));old=cur.fetchone()
        mark(scope+'-old-revision-immutable',old['result']==e['draft']['result'])
        body=dict(knowledge_base_id=kid,idempotency_key=scope+'-parallel-a',remote_processing_allowed=True)
        # The existing publication is reused under concurrent new request IDs.
        with ThreadPoolExecutor(2) as pool:
            futures=[pool.submit(call,'alice','/wiki/builds',dict(body,idempotency_key=scope+'-parallel-'+str(i))) for i in range(2)]
            pairs=[f.result() for f in futures]
        mark(scope+'-parallel-dedup',all(a==202 and b['build_id']==bid and b['reused'] for a,b in pairs))
        # Daily and queue reservations are transactionally counted; remove only these synthetic receipts.
        for mode in ['daily','queue']:
            prefix='m4-quota-'+scope+'-'+mode
            with cat.transaction() as cur:
                for i in range(10 if mode=='daily' else 8):
                    actor=run+'-alice' if mode=='daily' else 'quota-other'
                    cur.execute("INSERT INTO knowledge_wiki_builds(tenant_id,build_id,actor_id,kb_id,partition_id,request_hash,idempotency_key,input_hash,manifest,config,evidence,job_id,status) SELECT tenant_id,%s,%s,kb_id,%s,request_hash,%s,input_hash,manifest,config,evidence,job_id,%s FROM knowledge_wiki_builds WHERE build_id=%s",(prefix+str(i),actor,prefix,prefix+str(i),'failed' if mode=='daily' else 'draft',bid))
            try:expect(scope+'-'+mode+'-budget',call('alice','/wiki/builds',dict(body,idempotency_key=prefix,max_pages=13)),429)
            finally:
                with cat.transaction() as cur:cur.execute('DELETE FROM knowledge_wiki_builds WHERE build_id LIKE %s',(prefix+'%',))
        if enterprise:
            did=pub['scopes'][scope]['added']['document_id']
            with cat.transaction() as cur:
                cur.execute('SELECT * FROM knowledge_document_acl WHERE tenant_id=%s AND doc_id=%s',('default',did));acl=cur.fetchall()
                cur.execute('DELETE FROM knowledge_document_acl WHERE tenant_id=%s AND doc_id=%s',('default',did))
            try:
                expect('enterprise-ACL-blocks-entire-page',call('alice',f'/wiki/builds/{bid}'),404)
                result=call('alice',f'/wiki/search?knowledge_base_id={kid}')
                mark('enterprise-ACL-no-title-or-count-leak',result[0]==404 or (result[0]==200 and result[1]['count']==0))
            finally:
                with cat.transaction() as cur:
                    for a in acl:cur.execute('INSERT INTO knowledge_document_acl(tenant_id,doc_id,subject_type,subject_id) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',(a['tenant_id'],a['doc_id'],a['subject_type'],a['subject_id']))
        else:
            expect('private-published-admin-denied',call('admin',f'/wiki/builds/{bid}',admin=True),404)
            expect('private-published-job-admin-denied',call('admin','/jobs/'+pub['scopes'][scope]['incremental']['job_id'],admin=True),404)
        details[scope]=dict(build_id=bid,pages=hits['count'])
    # Real public-source draft, explicitly reviewed separately.
    run='m4-public-20261023';enterprise=False;e=json.loads((out/'public-source.json').read_text());d=e['draft'];bid=d['build_id'];v=reviews['public-original']
    assert v['draft_sha256']==hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()
    expect('public-original-approve',call('alice',f'/wiki/builds/{bid}/review',dict(expected_input_hash=d['input_hash'],decision='approve',reason=v['rationale'])),200)
    expect('public-original-publish',call('alice',f'/wiki/builds/{bid}/publish',dict(expected_generation=0)),200)
    mark('public-original-real-usage',d['result']['usage']['provider_calls']==1 and d['result']['usage']['completion_tokens']<=4000)
    deletion=expect('public-copy-delete-source',call('alice','/knowledge/documents/'+e['document']['document_id'],method='DELETE'),202)
    result=call('alice',f'/wiki/search?knowledge_base_id={e["kb"]}')
    mark('source-delete-revokes-navigation',result[0] in {404,409,422} or (result[0]==200 and result[1]['count']==0))
    wait_job(deletion['job_id'])
finally:
    (out/'final-workflows.json').write_text(json.dumps(dict(checks=checks,details=details),indent=2,default=str))
print(json.dumps(dict(passed=len(checks))))
