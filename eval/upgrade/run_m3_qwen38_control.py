"""Serial matched-preview controls from immutable accepted M2 business code."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import time
import urllib.request
import urllib.error
import jwt

ROOT=Path('/app');BASE=ROOT/'datasets/finance_en_v1/evaluation';CANDIDATE=BASE/'runs/en_m3_performance_qwen38_remaining';OUT=BASE/'runs/en_m3_control_qwen37preview_m2'
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path):return json.loads(path.read_text())
def rows(path):return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--thinking',choices=['default','off','on'],required=True);parser.add_argument('--retry-request-id',action='append',default=[]);args=parser.parse_args()
    assert os.getenv('KNOWLEDGE_V2_ENABLED')=='true' and os.getenv('KNOWLEDGE_PARSE_V2_ENABLED')=='true'
    assert os.getenv('LLM_MODEL')=='qwen3.8-max-0902'
    wanted=None if args.thinking=='default' else 'true' if args.thinking=='on' else 'false'
    assert (os.getenv('LLM_ENABLE_THINKING') or None)==wanted
    checkout=read(ROOT/'datasets/m3_acceptance/m2-control-manifest.json')
    assert all(sha(ROOT/p)==value for p,value in checkout['files'].items())
    benchmark=BASE/'benchmark_v1.json';assert sha(benchmark)==(BASE/'benchmark_v1.sha256').read_text().strip()
    cases={c['id']:c for c in read(benchmark)['cases']}
    latest={r['request_id']:r for r in rows(CANDIDATE/'performance_raw.jsonl')};assert len(latest)==21
    reviews=read(CANDIDATE/'performance_adjudications.json')
    assert set(reviews)==set(latest) and all(reviews[rid]['answer_correct'] is True and reviews[rid]['record_sha256']==hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest() for rid,r in latest.items()),'Candidate semantic review must pass before matched controls'
    profiles={p.stem:read(p) for p in (CANDIDATE/'resume_profiles').glob('*.json')}
    selected=[r for r in latest.values() if r['model']=='qwen3.8-max-0902' and (profiles[r['runtime_profile']]['environment'].get('LLM_ENABLE_THINKING') or None)==wanted]
    assert args.thinking=='on' and len(selected)==21
    keys=list(profiles[selected[0]['runtime_profile']]['environment'])
    environment={key:os.getenv(key) for key in keys}
    for record in selected:
        target=profiles[record['runtime_profile']]['environment']
        assert all(environment.get(k)==v for k,v in target.items() if k not in {'KNOWLEDGE_MULTIMODAL_ENABLED'}),(record['request_id'],'config mismatch')
    OUT.mkdir(exist_ok=True);raw=OUT/'performance_raw.jsonl';done={r['request_id'] for r in rows(raw)}
    prior={r['request_id']:r for r in rows(raw)}
    assert set(args.retry_request_id)<=set(prior),'Only existing failed requests may be explicitly retried'
    if args.retry_request_id:
        failures=read(OUT/'retained_failed_adjudications.json')
        assert all(any(v['request_id']==rid and v['answer_correct'] is False for v in failures) for rid in args.retry_request_id),'Explicit retained semantic failure required'
    profile=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');run=int(time.time())
    (OUT/(profile+'-profile.json')).write_text(json.dumps(dict(environment=environment,python=platform.python_version(),machine=platform.machine(),logical_cpu_count=os.cpu_count(),
        benchmark_sha256=sha(benchmark),checkout_manifest_sha256=sha(ROOT/'datasets/m3_acceptance/m2-control-manifest.json'),source_archive_sha256=checkout['archive_sha256'],explicit_retry_request_ids=args.retry_request_id,
        request_ids=[r['request_id'] for r in selected],note='Frozen accepted M2 business source. Serial real services; unique registered synthetic principal and session per request. Separate prespecified final-model experiment; historical cumulative attempts retained.'),indent=2))
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(90):
        try:
            with opener.open('http://127.0.0.1:8000/ready',timeout=2) as response:
                if response.status==200:break
        except OSError:pass
        time.sleep(1)
    else:raise RuntimeError('Control Agent not ready')
    def call(candidate,warmup=False):
        from agent.authz.store import permission_store
        rid=candidate['request_id'];case=cases[candidate['case_id']]
        user=f'qwen-control-{args.thinking}-{rid}-{run}'+('-warmup' if warmup else '')
        permission_store.upsert_user(user,'Synthetic matched Qwen control',tenant_id='default')
        now=int(time.time());claims=dict(sub=user,tenant_id='default',roles=['analyst','web_session'],permissions=['read','search','research'],iat=now,exp=now+14400)
        for key,env in [('iss','JWT_ISSUER'),('aud','JWT_AUDIENCE')]:
            if os.getenv(env):claims[key]=os.environ[env]
        token=jwt.encode(claims,os.environ['JWT_SECRET'],algorithm='HS256')
        request=urllib.request.Request('http://127.0.0.1:8000/api/chat',data=json.dumps(dict(query=case['query'],top_k=5,retrieval_mode='hybrid',session_id=user)).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        result=dict(request_id=rid,case_id=case['id'],model=os.getenv('LLM_MODEL'),thinking_profile=args.thinking,runtime_profile=profile,
                    candidate_record_sha256=hashlib.sha256(json.dumps(candidate,sort_keys=True).encode()).hexdigest(),started_at=datetime.now(timezone.utc).isoformat())
        started=time.perf_counter()
        try:
            with opener.open(request,timeout=180) as response:result.update(http_status=response.status,response=json.load(response))
        except urllib.error.HTTPError as exc:result.update(http_status=exc.code,error=exc.read().decode(errors='replace'))
        except Exception as exc:result['error']=f'{type(exc).__name__}: {exc}'
        result['elapsed_ms']=round((time.perf_counter()-started)*1000,2);return result
    pending=[r for r in selected if r['request_id'] not in done or r['request_id'] in args.retry_request_id]
    print('Matched Qwen controls',args.thinking,'remaining',len(pending),flush=True)
    if pending and not any(r.get('thinking_profile')==args.thinking and r.get('model')==os.getenv('LLM_MODEL') for r in rows(raw)):
        warm=call(dict(pending[0],case_id='EN-001',request_id='warmup-excluded'),True);(OUT/('warmup-'+args.thinking+'-'+profile+'.json')).write_text(json.dumps(warm,indent=2))
        assert warm.get('response',{}).get('status')=='success','Control warmup failed; retained without timing samples'
    with raw.open('a') as stream:
        for candidate in pending:
            result=call(candidate);stream.write(json.dumps(result,ensure_ascii=False)+'\n');stream.flush()
            print(result['request_id'],result.get('response',{}).get('status','error'),result['elapsed_ms'],flush=True)
            if result.get('response',{}).get('status')!='success':raise RuntimeError('Control request failed; all attempts retained')
if __name__=='__main__':main()
