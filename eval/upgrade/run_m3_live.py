"""M3 real API/worker/object-store checks; original corpus remains unchanged."""
from pathlib import Path
import json,time
from io import BytesIO
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m3-http-helpers','exec'))
run='m3-'+uuid4().hex[:12];owned=[];checks=[];details={}
out=ROOT/'datasets/m3_acceptance';out.mkdir(exist_ok=True)
def mark(name,condition):
    checks.append(dict(name=name,passed=bool(condition)))
    assert condition,name
for _ in range(90):
    try:
        with opener.open('http://127.0.0.1:8000/ready',timeout=2) as response:
            if response.status==200:break
    except OSError:pass
    time.sleep(1)
else:raise RuntimeError('Agent not ready')
try:
    kb=expect('create-library',call('alice','/knowledge/libraries',dict(name=run,source_scope='personal',idempotency_key=run)),201)['knowledge_base_id'];owned.append(kb)
    from openpyxl import Workbook
    wb=Workbook();ws=wb.active;ws.title='Income';ws.append(['Metric','2024 USD million','2025 USD million']);ws.append(['Revenue',100,125]);ws.append(['Net income',20,30]);buffer=BytesIO();wb.save(buffer)
    sheet=expect('upload-cells',upload(kb,'sheet',buffer.getvalue(),filename='finance.xlsx'),202);wait_job(sheet['job_id'])
    route='/knowledge/documents/'+sheet['document_id']
    cells=expect('query-cells',call('alice',route+'/cells',dict(metric='Revenue')),200)
    mark('ambiguous-preserves-both-periods',cells['status']=='ambiguous' and cells['total_candidates']==2)
    ids=[c['evidence_id'] for c in sorted(cells['candidates'],key=lambda c:c['period'])]
    calc=expect('calculate-growth',call('alice','/knowledge/calculations',dict(operation='percent_change',evidence_ids=ids)),200)
    mark('exact-growth-full-leaves',calc['result']=='25.00' and len(calc['operands'])==2 and calc['dependencies_complete'] and not calc['citation_authority'])
    expect('other-owner-cannot-calculate',call('bob','/knowledge/calculations',dict(operation='sum',evidence_ids=ids)),404)
    expect('admin-cannot-read-private-derived',call('admin','/knowledge/derived/'+ids[0],admin=True),404)
    expect('raw-operands-refused',call('alice','/knowledge/calculations',dict(operation='sum',evidence_ids=ids,operands=[100,125])),422)
    expect('unknown-metric-missing',call('alice',route+'/cells',dict(metric='no-such-metric')),200)
    import fitz
    pdf=fitz.open();p=pdf.new_page(width=600,height=400)
    p.insert_text((40,40),'MERIDIAN BANK - Revenue (USD million)',fontsize=18)
    p.draw_rect(fitz.Rect(100,180,180,340),color=(0,0,.7),fill=(0,0,.7));p.draw_rect(fitz.Rect(300,140,380,340),color=(0,.5,0),fill=(0,.5,0))
    p.insert_text((115,365),'2024');p.insert_text((315,365),'2025');p.insert_text((115,170),'100');p.insert_text((315,130),'125')
    chart=expect('upload-chart',upload(kb,'chart',pdf.tobytes(),filename='revenue-chart.pdf'),202);pdf.close();wait_job(chart['job_id'])
    route='/knowledge/documents/'+chart['document_id']+'/inspect'
    body=dict(question='Describe how revenue changes between the two years. State any uncertainty.',page=1,bbox=[0,0,1,1],idempotency_key='chart')
    expect('remote-default-deny',call('alice',route,body),403)
    expect('other-owner-cannot-enable-remote',call('bob',f'/knowledge/libraries/{kb}/vision-policy',dict(remote_allowed=True,expected_revision=0),method='PUT'),404)
    expect('enable-remote-explicitly',call('alice',f'/knowledge/libraries/{kb}/vision-policy',dict(remote_allowed=True,expected_revision=0),method='PUT'),200)
    expect('policy-cas',call('alice',f'/knowledge/libraries/{kb}/vision-policy',dict(remote_allowed=True,expected_revision=0),method='PUT'),409)
    queued=expect('vision-enqueued',call('alice',route,body),202);details['request']=queued
    retry=expect('vision-idempotent',call('alice',route,body),202);mark('same-job-on-retry',retry['job_id']==queued['job_id'])
    expect('vision-idempotency-conflict',call('alice',route,dict(body,question='A different question')),409)
    expect('private-job-admin-denied',call('admin','/jobs/'+queued['job_id'],admin=True),404)
    result_job=wait_job(queued['job_id']);details['job']=result_job
    result=expect('vision-result',call('alice','/knowledge/derived/'+queued['analysis_id']),200);details['vision']=result
    mark('vision-derived-only',result['status']=='needs_review' and result['evidence_kind']=='vision_analysis' and not result['citation_authority'] and result['extracted_values']==[])
    mark('real-vision-output',bool(result['interpretation']) and result['model_id']=='qwen3-vl-plus' and result['usage']['actual_pixels']<=4000000)
    cache=expect('vision-cache',call('alice',route,dict(body,idempotency_key='cache')),202);mark('cache-reuses-scoped-result',cache['analysis_id']==queued['analysis_id'])
    cat=catalog();ctx=AccessContext(user_id=run+'-alice',tenant_id='default')
    with cat.transaction() as cur:
        cur.execute('SELECT * FROM knowledge_vision_budgets WHERE tenant_id=%s AND actor_id=%s',('default',ctx.user_id));budget=cur.fetchone()
    mark('one-budget-reservation',budget['reserved_calls']==1)
    deletion=expect('delete-sheet',call('alice','/knowledge/documents/'+sheet['document_id'],method='DELETE'),202)
    expect('deleted-leaf-revokes-calculation',call('alice','/knowledge/derived/'+calc['evidence_id']),404);wait_job(deletion['job_id'])
    with cat.transaction() as cur:
        cur.execute("SELECT state,object_key FROM knowledge_m3_artifacts WHERE tenant_id=%s AND actor_id=%s AND kind IN ('table_cell','calculation')",('default',ctx.user_id));receipts=cur.fetchall()
    mark('derived-receipts-tombstoned',all(r['state']=='deleted' for r in receipts))
    for receipt in receipts:
        try:cat.objects.get_bytes(receipt['object_key'])
        except Exception as exc:mark('derived-blob-cleaned',getattr(exc,'code',None)=='NoSuchKey')
        else:raise AssertionError('derived bytes remain')
finally:
    cleanup_errors=[]
    for kid in owned:
        try:
            response=call('alice','/knowledge/libraries/'+kid,method='DELETE')
            if response[0]==202:
                for jid in response[1].get('job_ids',[]):wait_job(jid)
        except Exception as exc:cleanup_errors.append(type(exc).__name__)
    (out/(run+'-live.json')).write_text(json.dumps(dict(run_id=run,checks=checks,details=details,cleanup_errors=cleanup_errors),indent=2,default=str),encoding='utf-8')
print(json.dumps(dict(run_id=run,passed=len(checks))))
