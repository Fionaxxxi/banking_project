"""Isolated enterprise/personal M2 ingestion, review, retrieval and cleanup."""
from pathlib import Path
import json,time
from io import BytesIO
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
# Reuse the already exercised HTTP/JWT helpers, not their M1 test execution.
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0], 'm1-http-helpers','exec'))
run='m2-'+uuid4().hex[:12];owned=[];checks=[]
for _ in range(60):
    try:
        with opener.open('http://127.0.0.1:8000/ready',timeout=2) as response:
            if response.status==200:break
    except OSError:pass
    time.sleep(1)
else:raise RuntimeError('Agent not ready; no M2 requests sent')


def put(kid,content,filename,extra=None,admin=False):
    boundary='m2'+uuid4().hex
    fields={'idempotency_key':uuid4().hex,**(extra or {})}
    parts=[f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k,v in fields.items()]
    parts += [f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()+content+b'\r\n',f'--{boundary}--\r\n'.encode()]
    return expect('upload-'+filename,call('alice',f'/knowledge/libraries/{kid}/documents',raw=(b''.join(parts),'multipart/form-data; boundary='+boundary),admin=admin),202)


def mark(name,condition):
    checks.append(dict(name=name,passed=bool(condition)))
    assert condition,name


try:
    personal=expect('personal-library',call('alice','/knowledge/libraries',{'name':run,'source_scope':'personal','idempotency_key':'personal'}),201)['knowledge_base_id'];owned.append(personal)
    enterprise=expect('enterprise-library',call('alice','/knowledge/libraries',{'name':run+'-enterprise','source_scope':'enterprise','idempotency_key':'enterprise'},admin=True),201)['knowledge_base_id'];owned.append(enterprise)
    # Exactly the same original bytes through both paths.
    import fitz
    with fitz.open() as pdf:
        p=pdf.new_page(width=600,height=400)
        p.insert_text((40,100),'ACME FINANCIAL REPORT 2025',fontsize=20)
        p.insert_text((40,160),'Cash and cash equivalents: 12,345 million dollars.',fontsize=16)
        p.insert_text((40,210),'Total liabilities: 6,789 million dollars.',fontsize=16)
        png=p.get_pixmap(dpi=150).tobytes('png')
        with fitz.open() as scanned:
            page=scanned.new_page(width=600,height=400);page.insert_image(page.rect,stream=png);scan=scanned.tobytes()
    records=[]
    for name,kid,admin in [('personal',personal,False),('enterprise',enterprise,True)]:
        accepted=put(kid,scan,name+'.pdf',admin=admin);job=wait_job(accepted['job_id'])
        mark(name+'-worker-published',job['result']['status']=='active')
        did,vid=accepted['document_id'],accepted['document_version_id'];records.append(accepted)
        result=expect(name+'-parse-result',call('alice',f'/knowledge/documents/{did}/versions/{vid}/parse'),200)
        mark(name+'-real-ocr',all(v in str(result['result']['blocks']) for v in ('12,345','6,789')))
        mark(name+'-coverage',result['result']['coverage_status']=='complete' and result['result']['processed_pages']==[1])
        expect(name+'-real-preview',call('alice',f'/knowledge/documents/{did}/versions/{vid}/previews/1'),200)
        if name=='personal':
            for actor,tenant,admin_flag in [('bob','default',False),('admin','default',True),('alice',run+'-other',False)]:
                expect('private-parse-denied-'+actor+tenant,call(actor,f'/knowledge/documents/{did}/versions/{vid}/parse',tenant=tenant,admin=admin_flag),404)
                expect('private-preview-denied-'+actor+tenant,call(actor,f'/knowledge/documents/{did}/versions/{vid}/previews/1',tenant=tenant,admin=admin_flag),404)
            cat=catalog();ctx=AccessContext(user_id=run+'-alice',tenant_id='default')
            with cat.transaction() as cur:doc,kb,v=cat.version(cur,ctx,did)
            projection=json.loads(cat.objects.get_bytes(v['projection_key']))
            found=index.search(cat.ref(ctx,doc,kb,v),v,projection,'cash equivalents', 'hybrid',3)
            mark('real-milvus-bm25-location',bool(found) and any(c['metadata']['source_regions'] for c in found))
    a,b=[expect('same-source-'+str(i),call('alice',f'/knowledge/documents/{r["document_id"]}/versions/{r["document_version_id"]}/parse'),200)['result'] for i,r in enumerate(records)]
    mark('enterprise-personal-same-structure',[(x['display_text'],x['regions']) for x in a['blocks']]==[(x['display_text'],x['regions']) for x in b['blocks']])
    # Missing spreadsheet formula cache is held for explicit review, old version stays active.
    from openpyxl import Workbook
    wb=Workbook();ws=wb.active;ws.title='Finance';ws.append(['Metric','Amount']);ws.append(['Cash',1200]);ws.append(['Total','=SUM(B2:B2)']);buf=BytesIO();wb.save(buf)
    base=put(personal,b'# ACME\n\nACME reported cash of USD 100 million in 2025.\n','base.md');wait_job(base['job_id'])
    candidate=put(personal,buf.getvalue(),'formula.xlsx',{'document_id':base['document_id'],'expected_version':1})
    job=wait_job(candidate['job_id']);mark('quality-review-terminal-job',job['result']['status']=='needs_review')
    body=expect('old-version-still-readable',call('alice','/knowledge/documents/'+base['document_id']),200);mark('old-version-not-overwritten',body['source']['version']==1 and '100' in body['content'])
    did,vid=candidate['document_id'],candidate['document_version_id'];route=f'/knowledge/documents/{did}/versions/{vid}'
    result=expect('formula-review-result',call('alice',route+'/parse'),200)
    cell=next(c for t in result['result']['tables'] for c in t['cells'] if c['value_type']=='formula')
    mark('formula-value-not-fabricated',cell['normalized_value'] is None)
    review=dict(run_id=result['result']['parse_run_id'],expected_projection_hash=result['projection_hash'],decision='approve',reason='Checked original formula and its single cash operand: 1200.',
                table_decisions={t['table_id']:'accepted' for t in result['result']['tables']},corrections={cell['cell_id']:'1200'})
    expect('other-owner-cannot-review',call('bob',route+'/review',review),404)
    stale=dict(review,expected_projection_hash='0'*64);expect('stale-review-hash-rejected',call('alice',route+'/review',stale),409)
    reviewed=expect('review-queued',call('alice',route+'/review',review),200);wait_job(reviewed['job_id'])
    expect('review-cannot-repeat',call('alice',route+'/review',review),409)
    after=expect('review-published',call('alice',route+'/parse'),200)
    mark('immutable-review-audit',len(after['reviews'])==1 and after['reviews'][0]['actor_id']==run+'-alice')
    corrected=next(c for t in after['result']['tables'] for c in t['cells'] if c['cell_id']==cell['cell_id'])
    mark('original-and-correction-preserved',corrected['original_extracted_text']=='' and corrected['raw_text']=='1200' and corrected['review_id']==reviewed['review_id'])
    latest=expect('review-activates-version',call('alice','/knowledge/documents/'+did),200);mark('reviewed-version-is-active',latest['source']['version']==2)
    # Previews and parse projections are inaccessible immediately after tombstone.
    first=records[0];deletion=expect('delete-parse-document',call('alice','/knowledge/documents/'+first['document_id'],method='DELETE'),202)
    expect('deleted-preview-denied',call('alice',f'/knowledge/documents/{first["document_id"]}/versions/{first["document_version_id"]}/previews/1'),404)
    wait_job(deletion['job_id'])
    with cat.transaction() as cur:
        cur.execute('SELECT previews,projection_key FROM knowledge_parse_runs WHERE tenant_id=%s AND version_id=%s',('default',first['document_version_id']));saved=cur.fetchone()
    for key in [saved['projection_key'],*[p['object_key'] for p in saved['previews']]]:
        try:cat.objects.get_bytes(key)
        except Exception as exc:mark('parse-artifact-physically-cleaned',getattr(exc,'code',None)=='NoSuchKey')
        else:raise AssertionError('parse artifact remains')
finally:
    cleanup_errors=[]
    for kid in owned:
        try:
            response=call('alice','/knowledge/libraries/'+kid,method='DELETE',admin=kid==locals().get('enterprise'))
            if response[0]==202:
                for jid in response[1].get('job_ids',[]):wait_job(jid)
        except Exception as exc:cleanup_errors.append(type(exc).__name__)
    out=ROOT/'datasets/m2_acceptance';out.mkdir(exist_ok=True)
    (out/(run+'-live.json')).write_text(json.dumps(dict(run_id=run,checks=checks,isolated=True,cleanup_errors=cleanup_errors),indent=2),encoding='utf-8')
print(json.dumps(dict(run_id=run,passed=len(checks))))
