"""No-provider negative checks using the existing queue and resource lease."""
from pathlib import Path
import json,time
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m3-safety-helpers','exec'))
run='m3-safety-'+uuid4().hex[:10];owned=[];checks=[];details={}
out=ROOT/'datasets/m3_acceptance';out.mkdir(exist_ok=True)
cat=catalog();lock=None
for _ in range(120):
    try:
        with opener.open('http://127.0.0.1:8000/ready',timeout=2) as response:
            if response.status==200:break
    except OSError:pass
    time.sleep(1)
else:raise RuntimeError('Agent not ready; no safety fixture created')
try:
    kb=expect('library',call('alice','/knowledge/libraries',dict(name=run,idempotency_key=run)),201)['knowledge_base_id'];owned.append(kb)
    import fitz,psycopg
    pdf=fitz.open();p=pdf.new_page();p.insert_text((72,72),'MERIDIAN Financial Report 2025. Revenue USD 125 million.')
    doc=expect('upload',upload(kb,'source',pdf.tobytes(),filename='safety.pdf'),202);wait_job(doc['job_id'])
    policy='/knowledge/libraries/'+kb+'/vision-policy';route='/knowledge/documents/'+doc['document_id']+'/inspect'
    expect('consent',call('alice',policy,dict(remote_allowed=True,expected_revision=0),method='PUT'),200)
    # Keep real workers before provider dispatch while exercising cancellation and revocation.
    lock=psycopg.connect(cat.dsn,autocommit=True)
    lock.execute("SELECT pg_advisory_lock(hashtextextended('knowledge-vision-resource',0))")
    body=dict(question='Describe this chart region.',idempotency_key='cancel')
    queued=expect('enqueue-cancellable',call('alice',route,body),202)
    for _ in range(30):
        state=expect('poll-cancellable',call('alice','/jobs/'+queued['job_id']),200)
        if state['status']=='running':break
        time.sleep(.5)
    expect('request-cancel',call('alice','/jobs/'+queued['job_id']+'/cancel',{},method='POST'),200)
    wait_job(queued['job_id'],'cancelled')
    expect('cancel-has-no-result',call('alice','/knowledge/derived/'+queued['analysis_id']),404)
    revoking=expect('enqueue-before-revoke',call('alice',route,dict(body,idempotency_key='revoke')),202)
    expect('revoke-policy',call('alice',policy,dict(remote_allowed=False,expected_revision=1),method='PUT'),200)
    failed=wait_job(revoking['job_id'],'failed');assert failed['error_message']=='vision_policy_changed'
    expect('revoked-has-no-result',call('alice','/knowledge/derived/'+revoking['analysis_id']),404)
    expect('revoked-no-new-call',call('alice',route,dict(body,idempotency_key='revoked')),403)
    expect('re-enable',call('alice',policy,dict(remote_allowed=True,expected_revision=2),method='PUT'),200)
    with cat.transaction() as cur:
        cur.execute('UPDATE knowledge_vision_budgets SET reserved_calls=20 WHERE tenant_id=%s AND actor_id=%s',('default',run+'-alice'))
    expect('user-daily-budget-denied',call('alice',route,dict(body,idempotency_key='over-budget')),429)
    with cat.transaction() as cur:
        cur.execute('SELECT COUNT(*) AS n FROM knowledge_vision_requests WHERE tenant_id=%s AND actor_id=%s',('default',run+'-alice'));assert cur.fetchone()['n']==2
        cur.execute('SELECT actual_pixels FROM knowledge_vision_usage WHERE tenant_id=%s AND analysis_id=ANY(%s)',('default',[queued['analysis_id'],revoking['analysis_id']]))
        assert all(r['actual_pixels'] is None for r in cur.fetchall())
    checks.append(dict(name='cancel-revoke-budget-have-no-provider-result',passed=True))
finally:
    if lock:lock.close()
    errors=[]
    for kid in owned:
        try:
            response=call('alice','/knowledge/libraries/'+kid,method='DELETE')
            if response[0]==202:
                for jid in response[1].get('job_ids',[]):wait_job(jid)
        except Exception as exc:errors.append(type(exc).__name__)
    (out/(run+'.json')).write_text(json.dumps(dict(checks=checks,cleanup_errors=errors),indent=2),encoding='utf-8')
print(json.dumps(dict(run_id=run,passed=len(checks))))
