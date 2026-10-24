"""Serial, model/config-matched M0 controls for the fixed final Qwen 3.7 workload."""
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

ROOT=Path('/app');BASE=ROOT/'datasets/finance_en_v1/evaluation';CANDIDATE=BASE/'runs/en_m1_performance_qwen37';OUT=BASE/'runs/en_m1_control_qwen37_paired'
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path):return json.loads(path.read_text())
def rows(path):return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--thinking',choices=['default','off'],required=True);args=parser.parse_args()
    assert os.getenv('KNOWLEDGE_V2_ENABLED')=='false' and os.getenv('KNOWLEDGE_CATALOG_REQUIRED')=='false'
    assert os.getenv('LLM_MODEL')=='qwen3.7-max-2026-05-20'
    wanted=None if args.thinking=='default' else 'false'
    assert (os.getenv('LLM_ENABLE_THINKING') or None)==wanted
    checkout=read(ROOT/'datasets/m1_acceptance/qwen37-control-checkout-manifest.json')
    assert checkout['status']=='activated'
    assert all(sha(ROOT/r['path'])==r['m0_sha256'] for r in checkout['records'])
    assert all(sha(ROOT/path)==value for path,value in checkout['common_transport'].items())
    benchmark=BASE/'benchmark_v1.json';assert sha(benchmark)==(BASE/'benchmark_v1.sha256').read_text().strip()
    cases={c['id']:c for c in read(benchmark)['cases']}
    latest={r['request_id']:r for r in rows(CANDIDATE/'performance_raw.jsonl')};assert len(latest)==24
    profiles={p.stem:read(p) for p in (CANDIDATE/'resume_profiles').glob('*.json')}
    selected=[r for r in latest.values() if r['model']=='qwen3.7-max-2026-05-20' and (profiles[r['runtime_profile']]['environment'].get('LLM_ENABLE_THINKING') or None)==wanted]
    assert args.thinking=='off' and len(selected)==24
    keys=list(profiles[selected[0]['runtime_profile']]['environment'])
    environment={key:os.getenv(key) for key in keys}
    for record in selected:
        target=profiles[record['runtime_profile']]['environment']
        assert all(environment.get(k)==v for k,v in target.items() if k not in {'KNOWLEDGE_V2_ENABLED','KNOWLEDGE_CATALOG_REQUIRED','KNOWLEDGE_INDEX_DIR'}),(record['request_id'],'config mismatch')
    OUT.mkdir(exist_ok=True);raw=OUT/'performance_raw.jsonl';done={r['request_id'] for r in rows(raw)}
    assert not any(r.get('error') for r in rows(raw)),'Retained failure requires an explicit reviewed retry policy'
    profile=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');run=int(time.time())
    (OUT/(profile+'-profile.json')).write_text(json.dumps(dict(environment=environment,python=platform.python_version(),machine=platform.machine(),logical_cpu_count=os.cpu_count(),
        benchmark_sha256=sha(benchmark),checkout_manifest_sha256=sha(ROOT/'datasets/m1_acceptance/qwen37-control-checkout-manifest.json'),common_transport=checkout['common_transport'],
        request_ids=[r['request_id'] for r in selected],note='Frozen M0 business source with shared current model-transport settings/client. Serial real services; unique registered synthetic principal and session per request. Separate prespecified final-model experiment; historical cumulative attempts retained.'),indent=2))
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
        now=int(time.time());claims=dict(sub=user,tenant_id='default',roles=['analyst'],permissions=['read','search','research'],iat=now,exp=now+14400)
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
    pending=[r for r in selected if r['request_id'] not in done]
    print('Matched Qwen controls',args.thinking,'remaining',len(pending),flush=True)
    if pending and not any(r.get('thinking_profile')==args.thinking for r in rows(raw)):
        warm=call(pending[0],True);(OUT/('warmup-'+args.thinking+'.json')).write_text(json.dumps(warm,indent=2))
        assert warm.get('response',{}).get('status')=='success','Control warmup failed; retained without timing samples'
    with raw.open('a') as stream:
        for candidate in pending:
            result=call(candidate);stream.write(json.dumps(result,ensure_ascii=False)+'\n');stream.flush()
            print(result['request_id'],result.get('response',{}).get('status','error'),result['elapsed_ms'],flush=True)
            if result.get('response',{}).get('status')!='success':raise RuntimeError('Control request failed; all attempts retained')
if __name__=='__main__':main()
