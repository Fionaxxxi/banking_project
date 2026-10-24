import json,os,sys,time,urllib.request,urllib.error
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'agent'))
import jwt,psycopg
from agent.config.settings import settings
run='m1-research-'+uuid4().hex[:10];checks=[];rid=None
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def call(actor,path,body=None,tenant='default',admin=False):
    claims={'sub':run+'-'+actor,'tenant_id':tenant,'roles':['web_session']+(['admin'] if admin else [])+(['service'] if actor=='service' else []),'permissions':['*'],'iss':settings.JWT_ISSUER,'aud':settings.JWT_AUDIENCE,'exp':int(time.time())+3600}
    data=json.dumps(body).encode() if body is not None else None
    request=urllib.request.Request('http://127.0.0.1:8000/api'+path,data=data,headers={'Authorization':'Bearer '+jwt.encode(claims,settings.JWT_SECRET,algorithm='HS256'),'Content-Type':'application/json'})
    try:
        with opener.open(request,timeout=180) as response:return response.status,json.load(response)
    except urllib.error.HTTPError as exc:return exc.code,exc.read().decode()
def expect(name,result,status):
    assert result[0]==status,(name,result);checks.append({'name':name,'passed':True});return result[1]
for attempt in range(45):
    try:
        with opener.open('http://127.0.0.1:8000/ready',timeout=2) as ready:
            if ready.status==200:break
    except (OSError,urllib.error.URLError):pass
    time.sleep(1)
else:raise RuntimeError('Agent not ready; no research tests sent')
try:
    expect('empty-enterprise-catalogue-denied',call('alice','/chat',{'query':'What was net income in 2025?'},tenant=run+'-empty'),409)
    expect('nonservice-topic-write-denied',call('alice','/topics/summarize',{'topic_id':'forged-topic','discussion_text':'forged facts','source_artifact_ids':['forged']}),403)
    expect('unknown-lineage-topic-write-denied',call('service','/topics/summarize',{'topic_id':'forged-topic','discussion_text':'forged facts','source_artifact_ids':['forged']}),404)
    expect('explicit-private-research-rejected',call('alice','/research/jobs',{'query':'Private financial research','source_selection':{'mode':'personal_only','personal_knowledge_base_ids':['forged-kb']}}),409)
    job=expect('enterprise-research-created',call('alice','/research/jobs',{'query':'Explain the FINOS Common Domain Model purpose using only local sources.','source_scope':['local'],'require_approval':True,'user_id':'forged-user','tenant_id':'forged-tenant','requester_roles':['admin']}),200)
    rid=job['research_id'];request=job['request']
    assert request['user_id']==run+'-alice' and request['tenant_id']=='default' and 'admin' not in request['requester_roles']
    assert len(request['knowledge_sources'])==29 and all(source['source_scope']=='enterprise' for source in request['knowledge_sources'])
    checks.append({'name':'research-identity-and-source-freeze-server-owned','passed':True})
    expect('owner-research-readable',call('alice','/research/jobs/'+rid),200)
    expect('other-owner-research-denied',call('bob','/research/jobs/'+rid),404)
    expect('other-tenant-admin-research-denied',call('admin','/research/jobs/'+rid,tenant=run+'-other',admin=True),404)
    expect('other-tenant-admin-approval-denied',call('admin','/research/jobs/'+rid+'/approval',tenant=run+'-other',admin=True),404)
    expect('research-plan-current-dependency',call('alice','/knowledge/artifacts/check',{'artifact_ids':[rid]}),200)
    with psycopg.connect(os.environ['DATABASE_URL']) as conn:conn.execute("UPDATE users SET active=FALSE WHERE tenant_id='default' AND user_id=%s",(run+'-alice',))
    expect('disabled-research-owner-denied',call('alice','/research/jobs/'+rid),403)
    expect('disabled-derived-plan-denied',call('alice','/knowledge/artifacts/check',{'artifact_ids':[rid]}),403)
finally:
    with psycopg.connect(os.environ['DATABASE_URL']) as conn:conn.execute("UPDATE users SET active=TRUE WHERE tenant_id='default' AND user_id=%s",(run+'-alice',))
    if rid:expect('research-fixture-cancelled',call('alice','/research/jobs/'+rid+'/cancel',{}),200)
    out=ROOT/'datasets/m1_acceptance';out.mkdir(exist_ok=True)
    (out/(run+'.json')).write_text(json.dumps({'run_id':run,'checks':checks},indent=2))
print(json.dumps({'passed':len(checks),'run_id':run}))
