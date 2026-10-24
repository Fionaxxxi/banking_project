"""Validate and remove only the two exact synthetic browser documents; record tenant negatives."""
import hashlib,json,os,sys,time,urllib.request,urllib.error
from pathlib import Path
ROOT=Path('/app')
for name in ('agent','toolset','data-pipeline','data-persistence'):sys.path.insert(0,str(ROOT/name))
import jwt,psycopg
from psycopg.rows import dict_row
from agent.service.document_lifecycle import DocumentLifecycleService
from agent.jobs.store import PostgresJobStore
from storage.object_store import get_object_store
from agent.research import get_research_application

base=ROOT/'datasets/finance_en_v1/repairs/native_preservation_v2'
state_file=base/(sys.argv[1] if len(sys.argv)>1 else 'browser-v5-state.json')
assert state_file.parent==base and state_file.name.startswith('browser-v') and state_file.suffix=='.json'
state=json.loads(state_file.read_text())
expected=state['expected_fixture_sha256']
assert len(expected)==64
observations=[]
def token(user,tenant):
    claims=dict(sub=user,tenant_id=tenant,roles=['analyst'],permissions=['read','search','research'],iat=int(time.time()),exp=int(time.time())+3600)
    for claim,key in [('iss','JWT_ISSUER'),('aud','JWT_AUDIENCE')]:
        if os.getenv(key):claims[claim]=os.environ[key]
    return jwt.encode(claims,os.environ['JWT_SECRET'],algorithm='HS256')
def request(path,tok,method='GET'):
    req=urllib.request.Request('http://127.0.0.1:8000/api/'+path,headers={'Authorization':'Bearer '+tok,'X-Roles':'admin','X-Tenant-Id':'default'},method=method)
    try:
        with urllib.request.urlopen(req,timeout=30) as r:return r.status,r.read()
    except urllib.error.HTTPError as e:return e.code,e.read()
jobs=PostgresJobStore(os.environ['DATABASE_URL']);service=DocumentLifecycleService(os.environ['DATABASE_URL'],get_object_store())
rid=state.get('research_id')
if rid:
    app=get_research_application();job=app.store.get(rid)
    assert job and job.request.query.startswith('Prepare a short research plan using only the local FINOS')
    code,_=request('research/jobs/'+rid,token(job.request.user_id,'m0-other-tenant'))
    assert code==404;observations.append({'case':'cross_tenant_research','status':code})
    code,_=request('research/jobs/'+rid+'/cancel',token(job.request.user_id,job.request.tenant_id),'POST')
    assert code==200;observations.append({'case':'synthetic_research_cancelled','status':code})
for key in ('upload','bob_upload'):
    item=state[key];doc_id=item['doc_id'];assert doc_id.startswith('upload-')
    with psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row) as c:
        row=c.execute('SELECT d.tenant_id,d.owner_user_id,v.content_hash,v.filename FROM documents d JOIN document_versions v ON d.tenant_id=v.tenant_id AND d.doc_id=v.doc_id WHERE d.doc_id=%s',(doc_id,)).fetchone()
    assert row and row['content_hash']==expected and row['filename']=='m0-browser-finance-20261020.pdf'
    owner=token(row['owner_user_id'],row['tenant_id']);other=token(row['owner_user_id'],'m0-other-tenant')
    # Wait for ingestion before deletion to avoid racing the same resource.
    for _ in range(120):
        j=jobs.get(item['job_id'])
        if j.status.value in ('succeeded','failed','cancelled'):break
        time.sleep(1)
    assert j.status.value=='succeeded'
    for path in ('documents/'+doc_id,'documents/'+doc_id+'/source','jobs/'+item['job_id']):
        code,_=request(path,other);assert code==404
        observations.append({'case':'cross_tenant_'+path,'status':code})
    deletion=service.mark_deleted(row['tenant_id'],doc_id,row['owner_user_id'])
    for path in ('documents/'+doc_id,'documents/'+doc_id+'/source'):
        code,_=request(path,owner);assert code==404
        observations.append({'case':'logical_deletion_'+path,'status':code})
    for _ in range(240):
        j=jobs.get(deletion)
        if j.status.value in ('succeeded','failed','cancelled'):break
        time.sleep(1)
    assert j.status.value=='succeeded',j.error_message
    observations.append({'case':'physical_deletion_'+doc_id,'status':'succeeded','job_id':deletion})
(base/(state_file.stem+'-cleanup.json')).write_text(json.dumps(observations,indent=2)+'\n')
print('Cross-tenant negatives and sequential synthetic cleanup passed:',len(observations),flush=True)
