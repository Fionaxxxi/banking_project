"""Real enterprise research with source freeze, plan and report approvals."""
import json
import os
import re
from pathlib import Path
import time
import urllib.request
import urllib.error
from uuid import uuid4
import jwt

ROOT=Path('/app'); run='m1-workflow-'+uuid4().hex[:10]; checks=[]; rid=None
out=ROOT/'datasets/m1_acceptance';out.mkdir(exist_ok=True)
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def call(path,body=None,method=None):
    now=int(time.time())
    claims=dict(sub=run,tenant_id='default',roles=['analyst','web_session'],permissions=['read','search','research'],iat=now,exp=now+3600)
    for key,env in [('iss','JWT_ISSUER'),('aud','JWT_AUDIENCE')]:
        if os.getenv(env):claims[key]=os.environ[env]
    token=jwt.encode(claims,os.environ['JWT_SECRET'],algorithm='HS256')
    request=urllib.request.Request('http://127.0.0.1:8000/api'+path,data=json.dumps(body).encode() if body is not None else None,method=method,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    with opener.open(request,timeout=180) as response:return json.load(response)
def record(name,passed,**details):
    checks.append(dict(name=name,passed=bool(passed),details=details));save();print(name,passed,flush=True)
    assert passed,name
def save():
    (out/(run+'.json')).write_text(json.dumps(dict(run_id=run,research_id=rid,checks=checks),indent=2))
try:
    for attempt in range(90):
        try:
            with opener.open('http://127.0.0.1:8000/ready',timeout=2) as response:
                if response.status==200:break
        except (OSError,urllib.error.URLError):pass
        time.sleep(1)
    else:raise RuntimeError('Agent not ready; no research requests sent')
    job=call('/research/jobs',dict(query='Explain the FINOS Common Domain Model purpose using only the local README. Write in English.',source_scope=['local'],require_approval=True,require_report_approval=True))
    rid=job['research_id'];record('research-frozen-enterprise-sources',len(job['request']['knowledge_sources'])==29 and all(s['source_scope']=='enterprise' for s in job['request']['knowledge_sources']))
    job=call('/research/jobs/'+rid+'/plan',dict(expected_version=job['plan']['version'],max_total_searches=2,max_parallel_tasks=1,tasks=[dict(task_id='finos-purpose',question='What is the purpose of the FINOS Common Domain Model according to the FINOS README?',source_scope=['local'],max_searches=2,acceptance_criteria=['Use local original evidence'],planned_tools=['search_local'])]),'PATCH')
    record('research-plan-patch',job['plan']['version']==2)
    job=call('/research/jobs/'+rid+'/approve',{})
    record('research-plan-approved',job['approved_plan_version']==2)
    for attempt in range(240):
        job=call('/research/jobs/'+rid)
        if job['status'] in ('failed','cancelled','completed') or job.get('approval_stage')=='final_report':break
        time.sleep(2)
    (out/(run+'-job.json')).write_text(json.dumps(job,ensure_ascii=False,indent=2))
    record('research-draft-report-generated',job.get('approval_stage')=='final_report' and bool(job.get('draft_report')),status=job['status'],error=job.get('error'))
    job=call('/research/jobs/'+rid+'/approve',{})
    record('research-report-approved',job['status']=='completed' and job.get('approved_report_version')==job.get('report_version'))
    (out/(run+'-completed-job.json')).write_text(json.dumps(job,ensure_ascii=False,indent=2))
    record('research-report-english',not re.search(r'[\u4e00-\u9fff]',job['report']))
    proof=call('/knowledge/artifacts/check',dict(artifact_ids=[rid]))
    record('research-report-current-sources',bool(job.get('report')) and bool(proof))
finally:
    save()
    if rid:
        try:
            current=call('/research/jobs/'+rid)
            if current['status']!='completed':call('/research/jobs/'+rid+'/cancel',{})
        except Exception:pass
