"""Actual business API, Redis workers, object store, Milvus and lexical indexes."""
import json,os,sys,time,urllib.request,urllib.error
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
for name in ('agent','data-persistence','data-pipeline','toolset'):sys.path.insert(0,str(ROOT/name))
import jwt
from agent.config.settings import settings
from agent.knowledge.runtime import catalog
from agent.authz.models import AccessContext
from agent.authz.context import current_access_context
from agent.knowledge.models import SourceSelection
from agent.knowledge import index
run='m1-'+uuid4().hex[:12];checks=[];owned=[]
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def call(actor,path,body=None,method=None,tenant='default',admin=False,raw=None):
    claims={'sub':run+'-'+actor,'tenant_id':tenant,'roles':['web_session']+(['admin'] if admin else []),'permissions':['*'],'iss':settings.JWT_ISSUER,'aud':settings.JWT_AUDIENCE,'exp':int(time.time())+3600}
    headers={'Authorization':'Bearer '+jwt.encode(claims,settings.JWT_SECRET,algorithm='HS256')}
    if raw is not None:data,ct=raw;headers['Content-Type']=ct
    elif body is not None:data=json.dumps(body).encode();headers['Content-Type']='application/json'
    else:data=None
    request=urllib.request.Request('http://127.0.0.1:8000/api'+path,data=data,headers=headers,method=method or ('POST' if data else 'GET'))
    try:
        with opener.open(request,timeout=90) as response:
            content=response.read();return response.status,json.loads(content) if 'json' in response.headers.get('Content-Type','') else content
    except urllib.error.HTTPError as exc:return exc.code,exc.read().decode()
def expect(name,result,status):
    assert result[0]==status,(name,result);checks.append({'name':name,'passed':True});return result[1]
def upload(kid,key,content=b'# Meridian Bank\n\nMeridian Bank reported net income of USD 731 million in 2025. Liquidity coverage ratio was 142 percent.\n',extra=None,filename='meridian.md'):
    boundary='boundary'+uuid4().hex
    fields={'idempotency_key':key,**(extra or {})}
    parts=[f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k,v in fields.items()]
    parts += [f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()+content+b'\r\n',f'--{boundary}--\r\n'.encode()]
    return call('alice',f'/knowledge/libraries/{kid}/documents',raw=(b''.join(parts),'multipart/form-data; boundary='+boundary))
def wait_job(jid,expected='succeeded'):
    for _ in range(120):
        status,value=call('alice','/jobs/'+jid)
        assert status==200,(status,value)
        if value['status']==expected:return value
        if value['status'] in {'failed','cancelled','succeeded'}:raise AssertionError(value)
        time.sleep(1)
    raise TimeoutError(jid)
try:
    kb=expect('create-private-library',call('alice','/knowledge/libraries',{'name':run,'idempotency_key':'create'}),201)['knowledge_base_id'];owned.append(kb)
    expect('owner-idempotency',call('alice','/knowledge/libraries',{'name':run,'idempotency_key':'create'}),201)
    expect('bob-cannot-list-documents',call('bob',f'/knowledge/libraries/{kb}/documents'),404)
    expect('tenant-cannot-list-documents',call('alice',f'/knowledge/libraries/{kb}/documents',tenant=run+'-other'),404)
    expect('admin-cannot-list-private-documents',call('admin',f'/knowledge/libraries/{kb}/documents',admin=True),404)
    accepted=expect('upload-accepted',upload(kb,'upload'),202);did=accepted['document_id']
    retry=expect('upload-retry',upload(kb,'upload'),202);assert retry==accepted
    expect('upload-request-digest-conflict',upload(kb,'upload',b'# Different bytes'),409)
    job=wait_job(accepted['job_id']);checks.append({'name':'real-worker-publication','passed':True})
    body=expect('read-active-projection',call('alice','/knowledge/documents/'+did),200)
    expect('bob-cannot-read-projection',call('bob','/knowledge/documents/'+did),404)
    cat=catalog();ctx=AccessContext(user_id=run+'-alice',tenant_id='default')
    expect('legacy-private-view-adapter',call('alice','/documents/'+did),200)
    expect('legacy-private-source-adapter',call('alice','/documents/'+did+'/source'),200)
    from io import BytesIO
    from docx import Document
    from openpyxl import Workbook
    import fitz
    formats={}
    word=Document();word.add_heading('Meridian Bank',0);word.add_paragraph('Meridian Bank reported net income of USD 731 million in 2025.');buffer=BytesIO();word.save(buffer);formats['docx']=buffer.getvalue()
    workbook=Workbook();worksheet=workbook.active;worksheet.title='Income';worksheet.append(['Meridian Bank','2025','Unit']);worksheet.append(['Net income',731,'USD million']);buffer=BytesIO();workbook.save(buffer);formats['xlsx']=buffer.getvalue()
    pdf=fitz.open();page=pdf.new_page();page.insert_text((72,72),'Meridian Bank reported net income of USD 731 million in 2025.');formats['pdf']=pdf.tobytes();pdf.close()
    for extension,content in formats.items():
        native=expect('native-'+extension+'-accepted',upload(kb,'native-'+extension,content,filename='native.'+extension),202);wait_job(native['job_id'])
        native_body=expect('native-'+extension+'-active',call('alice','/knowledge/documents/'+native['document_id']),200);assert '731' in native_body['content']
        with cat.transaction() as cur:native_doc,native_kb,native_version=cat.version(cur,ctx,native['document_id'])
        native_projection=json.loads(cat.objects.get_bytes(native_version['projection_key']))
        hits=index.search(native_body['source'],native_version,native_projection,'Meridian Bank net income', 'hybrid',3)
        assert hits and any('731' in hit['text'] for hit in hits);checks.append({'name':'native-'+extension+'-isolated-retrieval','passed':True})
    all_sources=cat.authorize(ctx,SourceSelection(mode='personal_only',personal_knowledge_base_ids=[kb]));assert len(all_sources)==4
    sources=[source for source in all_sources if source['document_id']==did];assert len(sources)==1
    with cat.transaction() as cur:doc,library,version=cat.version(cur,ctx,did)
    projection=json.loads(cat.objects.get_bytes(version['projection_key']))
    for mode in ('bm25','vector','hybrid'):
        hits=index.search(sources[0],version,projection,'Meridian Bank net income',mode,3)
        assert hits and '731' in hits[0]['text'];checks.append({'name':'isolated-real-'+mode,'passed':True})
    cat.record_artifact(ctx,run+'-answer',sources,run+'-session')
    expect('private-proof-current',call('alice','/knowledge/artifacts/check',{'artifact_ids':[run+'-answer']}),200)
    expect('private-proof-cannot-share',call('alice','/knowledge/artifacts/check',{'artifact_ids':[run+'-answer'],'share':True}),403)
    expect('forged-upload-owner-rejected',upload(kb,'forged-owner',extra={'owner_user_id':run+'-bob'}),422)
    expect('unsupported-file-rejected',upload(kb,'unsupported',filename='picture.png'),415)
    broken=expect('failed-replacement-accepted',upload(kb,'broken',b'%PDF-corrupt',{'document_id':did,'expected_version':1},filename='broken.pdf'),202)
    wait_job(broken['job_id'],'failed')
    current=expect('failed-replacement-preserves-active',call('alice','/knowledge/documents/'+did),200)
    assert current['source']['version']==1
    expect('failed-replacement-preserves-proof',call('alice','/knowledge/artifacts/check',{'artifact_ids':[run+'-answer']}),200)
    changed=expect('valid-replacement-accepted',upload(kb,'replacement',b'# Meridian Bank\n\nMeridian Bank reported net income of USD 932 million in 2025.\n',{'document_id':did,'expected_version':1}),202)
    wait_job(changed['job_id'])
    current=expect('replacement-activates-new-version',call('alice','/knowledge/documents/'+did),200)
    assert current['source']['version']==3 and '932' in current['content']
    expect('replacement-revokes-old-proof',call('alice','/knowledge/artifacts/check',{'artifact_ids':[run+'-answer']}),404)
    original=expect('historical-original-immutable',call('alice',f'/knowledge/documents/{did}/versions/{accepted["document_version_id"]}/source'),200)
    assert b'731' in original and b'932' not in original
    deletion=expect('delete-tombstone',call('alice','/knowledge/documents/'+did,method='DELETE'),202)
    expect('delete-idempotent',call('alice','/knowledge/documents/'+did,method='DELETE'),202)
    expect('deleted-proof-blocked',call('alice','/knowledge/artifacts/check',{'artifact_ids':[run+'-answer']}),404)
    expect('deleted-body-blocked',call('alice','/knowledge/documents/'+did),404)
    wait_job(deletion['job_id'])
    from pymilvus import utility
    index.connect()
    assert not utility.has_collection(version['collection_name'],using='knowledge')
    assert not index.version_directory(version['version_id']).exists()
    try:cat.objects.get_bytes(version['object_key'])
    except Exception as exc:
        assert getattr(exc,'code',None)=='NoSuchKey',type(exc).__name__
    else:raise AssertionError('original object remains')
    checks.append({'name':'physical-object-vector-lexical-cleanup','passed':True})
    draft=expect('attachment-context-owner-bound',call('alice','/knowledge/attachment-contexts',{}),201)
    attachment=expect('attachment-library-created',call('alice','/knowledge/libraries',{'name':run+'-ttl','source_scope':'attachment','context_id':draft['context_id'],'expires_at_ms':draft['expires_at_ms'],'idempotency_key':'ttl'}),201)['knowledge_base_id'];owned.append(attachment)
    timed=expect('attachment-upload-accepted',upload(attachment,'ttl-upload'),202);wait_job(timed['job_id'])
    with cat.transaction() as cur:cur.execute('UPDATE knowledge_bases SET expires_at_ms=0 WHERE tenant_id=%s AND kb_id=%s',('default',attachment))
    expect('expired-attachment-read-denied',call('alice','/knowledge/documents/'+timed['document_id']),404)
    cat.expire_attachments()
    with cat.transaction() as cur:
        cur.execute("SELECT id FROM platform_jobs WHERE resource_id=%s AND job_type='knowledge_deletion'",(timed['document_id'],));expiry_job=cur.fetchone()['id']
    wait_job(expiry_job);checks.append({'name':'expired-attachment-physical-cleanup-job','passed':True})
finally:
    cleanup=[]
    for kid in owned:
        response=call('alice','/knowledge/libraries/'+kid,method='DELETE');cleanup.append(response[0])
        if response[0]==202:
            for jid in response[1].get('job_ids',[]):wait_job(jid)
    out=ROOT/'datasets/m6_acceptance';out.mkdir(exist_ok=True)
    (out/(run+'-live-storage.json')).write_text(json.dumps({'run_id':run,'checks':checks,'cleanup_status':cleanup},indent=2))
print(json.dumps({'run_id':run,'passed':len(checks)}))

