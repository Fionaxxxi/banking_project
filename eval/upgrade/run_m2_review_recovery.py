"""Real SQL/object-store review recovery, unknown-commit retry, and lease fences."""
from pathlib import Path
from io import BytesIO
from uuid import uuid4
import json
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m2_live.py').read_text().split('\ntry:\n',1)[0],'m2-http-helpers','exec'))
run='m2-recovery-'+uuid4().hex[:10];owned=[];checks=[]
try:
    kid=expect('create',call('alice','/knowledge/libraries',{'name':run,'idempotency_key':run}),201)['knowledge_base_id'];owned.append(kid)
    from openpyxl import Workbook
    wb=Workbook();ws=wb.active;ws.append(['Metric','Amount']);ws.append(['Cash',1200]);ws.append(['Total','=SUM(B2:B2)']);buf=BytesIO();wb.save(buf)
    upload=put(kid,buf.getvalue(),'review.xlsx');job=wait_job(upload['job_id']);mark('review-held',job['result']['status']=='needs_review')
    did,vid=upload['document_id'],upload['document_version_id'];path=f'/knowledge/documents/{did}/versions/{vid}/parse'
    state=expect('original',call('alice',path),200)
    from agent.api.parse_routes import ParseReview
    from agent.knowledge.parsing import review,lease
    from types import SimpleNamespace
    cat=catalog();ctx=AccessContext(user_id=run+'-alice',tenant_id='default')
    table=state['result']['tables'][0];cell=next(c for c in table['cells'] if c['value_type']=='formula')
    body=ParseReview(run_id=state['result']['parse_run_id'],expected_projection_hash=state['projection_hash'],decision='approve',reason='Checked original fixture total against cash value.',table_decisions={table['table_id']:'accepted'},corrections={cell['cell_id']:'1200'})
    put_bytes=cat.objects.put_bytes
    def fail(*args,**kwargs):raise OSError('injected isolated fixture write failure')
    cat.objects.put_bytes=fail
    try:review(cat,ctx,did,vid,body)
    except OSError:mark('injected-write-failure-retained',True)
    else:raise AssertionError('Fault not exercised')
    finally:cat.objects.put_bytes=put_bytes
    with cat.transaction() as cur:
        cur.execute('SELECT status FROM knowledge_parse_runs WHERE tenant_id=%s AND version_id=%s',('default',vid));mark('durable-writing-receipt',cur.fetchone()['status']=='writing')
        cur.execute('SELECT COUNT(*) AS n FROM knowledge_parse_reviews WHERE tenant_id=%s AND version_id=%s',('default',vid));mark('durable-single-audit-before-blob',cur.fetchone()['n']==1)
        try:lease(cur,SimpleNamespace(id=upload['job_id'],worker_id='stale',version=0))
        except ValueError:mark('stale-worker-fenced',True)
        else:raise AssertionError('Stale lease accepted')
    reviewed=review(cat,ctx,did,vid,body);mark('same-request-recovers',reviewed['status']=='queued');wait_job(reviewed['job_id'])
    state=expect('published',call('alice',path),200);mark('recovery-published-once',state['status']=='published' and len(state['reviews'])==1)
    try:review(cat,ctx,did,vid,body)
    except Exception as exc:mark('unknown-commit-retry-no-second-publication',getattr(exc,'status_code',None)==409)
    else:raise AssertionError('Duplicate publication')
finally:
    errors=[]
    for kid in owned:
        try:
            response=call('alice','/knowledge/libraries/'+kid,method='DELETE')
            if response[0]==202:
                for jid in response[1].get('job_ids',[]):wait_job(jid)
        except Exception as exc:errors.append(type(exc).__name__)
    (ROOT/'datasets/m2_acceptance'/f'{run}.json').write_text(json.dumps(dict(run_id=run,checks=checks,cleanup_errors=errors,isolated=True),indent=2),encoding='utf-8')
print(json.dumps(dict(run_id=run,passed=len(checks))))
