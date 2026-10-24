"""Controlled ACL and version invalidation; no original business document is changed."""
import json,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m5-invalidation-http','exec'))
from agent.knowledge import memory_v5
from agent.knowledge.runtime import current_manifest
out=ROOT/'datasets/m5_acceptance';d=json.loads((out/'live.json').read_text(encoding='utf-8'));research=json.loads((out/'research.json').read_text(encoding='utf-8'));run=d['run_id'];checks=[]
def mark(n,ok):checks.append(dict(name=n,passed=bool(ok)));assert ok,n
cat=catalog();enterprise=d['scopes']['enterprise'];personal=d['scopes']['personal']
bob=AccessContext(tenant_id='default',user_id=run+'-bob')
cat.record_artifact(bob,run+'-enterprise-reader-proof',[enterprise['source']],run+'-bob-history')
expect('enterprise-revoke-reader',call('alice','/knowledge/documents/'+enterprise['source']['document_id']+'/acl',dict(entries=[dict(subject_type='user',subject_id=run+'-alice')]),method='PUT',admin=True),200)
expect('enterprise-revoked-original-denied',call('bob','/knowledge/documents/'+enterprise['source']['document_id']),404)
mark('enterprise-revoked-wiki-denied',call('bob','/wiki/online/search',dict(query='LCR',source_selection=dict(mode='enterprise_only',enterprise_knowledge_base_ids=[enterprise['kb']])))[0] in {403,404,409})
mark('enterprise-historical-proof-stale',call('bob','/knowledge/artifacts/check',dict(artifact_ids=[run+'-enterprise-reader-proof']))[0] in {403,404,409})
replacement=expect('private-replace-version',upload(personal['kb'],'m5-replacement-v2',b'# Meridian Bank replacement fixture\n\nThis is a fictional acceptance fixture. Meridian Bank reported revenue of USD 150 million in 2026.\n',extra={'document_id':personal['source']['document_id'],'expected_version':'1'},filename='m5-bank.md'),202)
wait_job(replacement['job_id'])
current=expect('read-replaced-source',call('alice','/knowledge/documents/'+personal['source']['document_id']),200)['source']
mark('new-version-active',current['version']==2 and current['document_version_id']!=personal['source']['document_version_id'])
for label,job in [('private',research['completed']),('mixed',research['mixed']['completed'])]:
    for route in ['', '/evidence','/export?format=markdown']:
        mark(label+'-stale-research-'+(route or 'read'),call('alice','/research/jobs/'+job['research_id']+route)[0] in {403,404,409})
ctx=AccessContext(user_id=run+'-alice',tenant_id='default');current_access_context.set(ctx)
fact=json.loads((out/'memory_sources.json').read_text(encoding='utf-8'))
current_manifest.set({'sources':[current],'expires_at_ms':int(time.time()*1000)+60000})
mark('replaced-source-fact-hidden',all(i['item_id']!=fact['fact']['item_id'] for i in memory_v5.items(cat,ctx)))
mark('replaced-source-tail-not-reused',not memory_v5.context(cat,ctx,fact['session_id']))
history=expect('read-history-after-replacement',call('alice','/chat/history?limit=200'),200)
qa=json.loads((out/'questions.json').read_text(encoding='utf-8'))
for label in ['personal','mixed']:
    row=next(r for r in history if r['trace_id']==qa['cases'][label]['response']['trace_id'])
    mark(label+'-history-redacted-after-replacement',row['assistant_answer']=='' and row['status']=='source_unverified')
(out/'invalidation.json').write_text(json.dumps(dict(checks=checks,replacement=replacement,current=current),indent=2),encoding='utf-8')
print(json.dumps({'checks':len(checks),'passed':all(c['passed'] for c in checks)}))
