"""Resumable real HTTP/queue/model builds; no result is auto-approved here."""
from pathlib import Path
import json,time
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-http-helpers','exec'))
run='m4-20261023-a';out=ROOT/'datasets/m4_acceptance';out.mkdir(exist_ok=True)
statepath=out/'real-builds.json';state=json.loads(statepath.read_text()) if statepath.exists() else dict(run_id=run,scopes={},checks=[])
checks=state['checks'];basecall=call;enterprise=False
def call(actor,*args,**kwargs):
    if actor=='alice' and enterprise:kwargs['admin']=True
    return basecall(actor,*args,**kwargs)
def save():statepath.write_text(json.dumps(state,indent=2,default=str),encoding='utf-8')
def mark(name,ok):
    checks.append(dict(name=name,passed=bool(ok)));save();assert ok,name
for _ in range(100):
    try:
        with opener.open('http://127.0.0.1:8000/ready',timeout=2) as r:
            if r.status==200:break
    except OSError:pass
    time.sleep(1)
else:raise RuntimeError('Agent not ready')
for scope in ['personal','enterprise']:
    enterprise=scope=='enterprise';entry=state['scopes'].setdefault(scope,{})
    if 'kb' not in entry:
        entry['kb']=expect(scope+'-library',call('alice','/knowledge/libraries',dict(name=run+'-'+scope,source_scope=scope,idempotency_key=scope)),201)['knowledge_base_id'];save()
    kb=entry['kb']
    text=(f'# Meridian Bank {scope}\n\nMeridian Bank UK is a fictional financial institution in this acceptance fixture. '
          'In 2025, Meridian Bank UK reported revenue of USD 125 million and net income of USD 30 million.\n\n'
          'Liquidity coverage ratio (LCR) is the ratio of high-quality liquid assets to net cash outflows over a 30-day stress period. '
          'This fixture does not state a current regulatory minimum.\n\n'
          'Common Equity Tier 1 (CET1) is a measure of core bank capital. The 2025 CET1 ratio for Meridian Bank UK was 14 percent.\n').encode()
    if 'document' not in entry:
        entry['document']=expect(scope+'-upload',upload(kb,scope,text,filename='bank-wiki.md'),202);save()
    wait_job(entry['document']['job_id'])
    body=dict(knowledge_base_id=kb,idempotency_key=scope+'-build',remote_processing_allowed=True)
    if 'build' not in entry:
        entry['build']=expect(scope+'-submit',call('alice','/wiki/builds',body),202);save()
    bid=entry['build']['build_id']
    if 'draft' not in entry:
        wait_job(entry['build']['job_id'])
        entry['draft']=expect(scope+'-draft',call('alice','/wiki/builds/'+bid),200);save()
    r=entry['draft']['result']
    mark(scope+'-all-three-types',{'concept','entity','topic_index'}=={p['page_type'] for p in r['pages']})
    mark(scope+'-derived-only',all(not p['citation_authority'] and p['evidence_kind']=='wiki_navigation' for p in r['pages']))
    expect(scope+'-review-required',call('alice','/wiki/builds/'+bid+'/publish',dict(expected_generation=0)),409)
    expect(scope+'-other-owner-denied',call('bob','/wiki/builds/'+bid),404)
    expect(scope+'-other-tenant-denied',call('alice','/wiki/builds/'+bid,tenant=run+'-other'),404)
    if scope=='personal':expect('private-admin-denied',call('admin','/wiki/builds/'+bid,admin=True),404)
    expect(scope+'-client-manifest-forgery',call('alice','/wiki/builds',dict(body,idempotency_key='forged',manifest=[])),422)
    mark(scope+'-not-published-before-review',call('alice',f'/wiki/search?knowledge_base_id={kb}')[1]['count']==0)
    save()
    print(json.dumps(dict(scope=scope,build_id=bid,pages=len(r['pages']),skipped=r['skipped'])),flush=True)
print('Real drafts saved; delegated semantic/source review required before approval.',flush=True)
