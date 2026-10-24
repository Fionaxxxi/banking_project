"""Real worker format matrix and parse-artifact TTL; isolated personal fixtures."""
from pathlib import Path
import json,time
from io import BytesIO
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m2_live.py').read_text().split('\ntry:\n',1)[0],'m2-http-helpers','exec'))
run='m2-formats-'+uuid4().hex[:10];checks=[];owned=[]
try:
    personal=expect('create-personal',call('alice','/knowledge/libraries',{'name':run,'idempotency_key':run}),201)['knowledge_base_id'];owned.append(personal)
    from docx import Document
    from openpyxl import Workbook
    formats={}
    doc=Document();doc.add_heading('ACME 2025',0);doc.add_paragraph('ACME cash and cash equivalents were USD 12345 million in 2025.');buf=BytesIO();doc.save(buf);formats['docx']=buf.getvalue()
    wb=Workbook();ws=wb.active;ws.title='Finance';ws.append(['Metric','2025 USD million']);ws.append(['Cash',12345]);ws.append(['Debt',6789]);buf=BytesIO();wb.save(buf);formats['xlsx']=buf.getvalue()
    formats['md']=b'# ACME 2025\n\nACME cash and cash equivalents were USD 12345 million in 2025.\n'
    formats['png']=(ROOT/'datasets/m2_acceptance/browser/location.png').read_bytes()
    cat=catalog();ctx=AccessContext(user_id=run+'-alice',tenant_id='default')
    for extension,content in formats.items():
        uploaded=put(personal,content,'format.'+extension);job=wait_job(uploaded['job_id']);mark(extension+'-worker-active',job['result']['status']=='active')
        did,vid=uploaded['document_id'],uploaded['document_version_id']
        result=expect(extension+'-parse',call('alice',f'/knowledge/documents/{did}/versions/{vid}/parse'),200)
        mark(extension+'-parse-published',result['status']=='published' and result['result']['acceptance']=='accepted')
        with cat.transaction() as cur:doc,kb,v=cat.version(cur,ctx,did)
        projection=json.loads(cat.objects.get_bytes(v['projection_key']))
        hits=index.search(cat.ref(ctx,doc,kb,v),v,projection,'ACME cash 2025','hybrid',3)
        mark(extension+'-real-retrieval',bool(hits) and any('12345' in h['text'].replace(',','') for h in hits))
        mark(extension+'-location',all(b['location_status']!='unavailable' for b in result['result']['blocks']))
    draft=expect('attachment-context',call('alice','/knowledge/attachment-contexts',{}),201)
    attachment=expect('attachment-library',call('alice','/knowledge/libraries',{'name':run+'-ttl','source_scope':'attachment','context_id':draft['context_id'],'expires_at_ms':draft['expires_at_ms'],'idempotency_key':'ttl'}),201)['knowledge_base_id'];owned.append(attachment)
    uploaded=put(attachment,formats['png'],'ttl.png');wait_job(uploaded['job_id']);did,vid=uploaded['document_id'],uploaded['document_version_id']
    with cat.transaction() as cur:
        cur.execute('SELECT projection_key,previews FROM knowledge_parse_runs WHERE tenant_id=%s AND version_id=%s',('default',vid));receipt=cur.fetchone()
        cur.execute('UPDATE knowledge_bases SET expires_at_ms=0 WHERE tenant_id=%s AND kb_id=%s',('default',attachment))
    expect('expired-parse-denied',call('alice',f'/knowledge/documents/{did}/versions/{vid}/parse'),404)
    expect('expired-preview-denied',call('alice',f'/knowledge/documents/{did}/versions/{vid}/previews/1'),404)
    cat.expire_attachments()
    with cat.transaction() as cur:
        cur.execute("SELECT id FROM platform_jobs WHERE resource_id=%s AND job_type='knowledge_deletion'",(did,));jid=cur.fetchone()['id']
    wait_job(jid)
    for key in [receipt['projection_key'],*[p['object_key'] for p in receipt['previews']]]:
        try:cat.objects.get_bytes(key)
        except Exception as exc:mark('ttl-parse-artifact-physically-removed',getattr(exc,'code',None)=='NoSuchKey')
        else:raise AssertionError('Expired parse artifact remains')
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
