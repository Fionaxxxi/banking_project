"""Prespecified serial alternating M5-control/M6-candidate model-matched pairs."""
import argparse,hashlib,json,os,sys,time,urllib.request,urllib.error
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[2]
for folder in ('agent','data-persistence','toolset','data-pipeline'):sys.path.insert(0,str(ROOT/folder))

def main():
    import jwt
    from agent.authz.store import permission_store
    parser=argparse.ArgumentParser();parser.add_argument('--model',required=True);parser.add_argument('--retry',action='append',default=[]);parser.add_argument('--resume-model-change',action='store_true');parser.add_argument('--complete-model-pair',action='append',default=[]);args=parser.parse_args()
    assert os.getenv('LLM_MODEL')==args.model
    out=ROOT/'datasets/m6_acceptance';plan=out/'performance-plan.json'
    cases={c['id']:c for c in json.loads((ROOT/'datasets/finance_en_v1/evaluation/benchmark_v1.json').read_text(encoding='utf-8'))['cases']}
    ids=['EN-001','EN-017','EN-041','EN-044','EN-053','EN-062','EN-068','EN-073']
    source_files=[p for folder in ('agent/agent','toolset/retrieval','toolset/tool_layer') for p in (ROOT/folder).rglob('*.py')]
    frozen={'model':args.model,'thinking':os.getenv('LLM_ENABLE_THINKING'),'case_ids':ids,'repetitions':3,'pairs':24,
        'candidate_source_sha256':{p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(source_files)},
        'control_archive_sha256':'8a493684591bae1ef58c8f6d12e3ad97e1c462a08bd9bb6f741e6382c0e6c168',
        'control':'Frozen accepted M5 code on port8002, same existing container and dependencies. New online flags disabled.',
        'candidate':'Current candidate on port8000; empty unique sessions; original29corpus.',
        'schedule':'Alternating baseline/candidate, serial; one excluded warmup per endpoint; no quality jobs overlap.',
        'protocol_sha256':hashlib.sha256((out/'frozen_protocol.json').read_bytes()).hexdigest()}
    if plan.exists():
        original=json.loads(plan.read_text(encoding='utf-8'))
        assert {k:v for k,v in original.items() if k!='model'}=={k:v for k,v in frozen.items() if k!='model'},'Frozen source/protocol changed'
        if original['model']!=args.model:
            segment=out/('performance-segment-'+args.model+'.json')
            if segment.exists():assert json.loads(segment.read_text(encoding='utf-8'))==frozen
            else:
                assert args.resume_model_change,'Explicit model change authorization required'
                with segment.open('x',encoding='utf-8') as stream:json.dump(frozen,stream,indent=2)
    else:
        with plan.open('x',encoding='utf-8') as stream:json.dump(frozen,stream,indent=2)
    raw=out/'performance_raw.jsonl';rows=[json.loads(l) for l in raw.read_text(encoding='utf-8').splitlines()] if raw.exists() else []
    done={r['request_id']:r for r in rows}
    assert all(key in done and done[key].get('response',{}).get('status')!='success' for key in args.retry)
    for pair in args.complete_model_pair:
        for mode in ['baseline','candidate']:
            r=done.get(pair+'-'+mode)
            assert r and r['model']!=args.model and r.get('response',{}).get('status')=='success','Only missing complete model-switch pairs can be supplemented'
            args.retry.append(pair+'-'+mode)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for port in [8002,8000]:
        with opener.open(f'http://127.0.0.1:{port}/ready',timeout=10) as response:assert json.load(response)['status']=='ready'
    def request(case,mode,rid):
        now=int(time.time());user='m6-perf-'+rid+'-'+str(now)
        permission_store.upsert_user(user,'M6 paired performance',tenant_id='default')
        claims=dict(sub=user,tenant_id='default',roles=['analyst','web_session'],permissions=['read','search','research'],iat=now,exp=now+3600)
        for claim,env in [('iss','JWT_ISSUER'),('aud','JWT_AUDIENCE')]:
            if os.getenv(env):claims[claim]=os.environ[env]
        token=jwt.encode(claims,os.environ['JWT_SECRET'],algorithm='HS256')
        body=dict(query=case['query'],session_id=user,top_k=5,retrieval_mode='hybrid')
        if not case['answerable']:body['filters']={'doc_ids':case['expected_doc_ids']}
        port=8002 if mode=='baseline' else 8000
        req=urllib.request.Request(f'http://127.0.0.1:{port}/api/chat',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        row={'request_id':rid,'case_id':case['id'],'mode':mode,'model':args.model,'started_at':datetime.now(timezone.utc).isoformat(),
             'attempt':sum(r['request_id']==rid for r in rows)+1,'plan_sha256':hashlib.sha256(plan.read_bytes()).hexdigest()}
        start=time.monotonic()
        try:
            with opener.open(req,timeout=180) as response:row.update(http_status=response.status,response=json.load(response))
        except urllib.error.HTTPError as exc:row.update(http_status=exc.code,error=exc.read().decode(errors='replace'))
        except Exception as exc:row['error']=type(exc).__name__+': '+str(exc)
        row['elapsed_ms']=round((time.monotonic()-start)*1000,2)
        row['segment_sha256']=hashlib.sha256(json.dumps(frozen,sort_keys=True).encode()).hexdigest()
        if rid in done:row['supersedes_sha256']=hashlib.sha256(json.dumps(done[rid],sort_keys=True).encode()).hexdigest()
        if rid.rsplit('-',1)[0] in args.complete_model_pair:row['reason']='Complete missing same-model pair after authorized provider model switch; prior successful model segment retained.'
        return row
    for mode in ['baseline','candidate']:
        warm=out/('performance-warmup-'+args.model+'-'+mode+'.json')
        if not warm.exists():
            value=request(cases[ids[0]],mode,'warmup-'+mode)
            warm.write_text(json.dumps(value,indent=2),encoding='utf-8')
            assert value.get('response',{}).get('status')=='success','Warmup failed and retained'
    for repeat in range(1,4):
        for cid in ids:
            for mode in ['baseline','candidate']:
                rid=f'{cid}-r{repeat}-{mode}'
                if rid in done and rid not in args.retry:continue
                if mode=='candidate':
                    baseline=done.get(f'{cid}-r{repeat}-baseline')
                    assert baseline and baseline['model']==args.model,'Each pair must use the same model'
                value=request(cases[cid],mode,rid)
                with raw.open('a',encoding='utf-8') as stream:stream.write(json.dumps(value,ensure_ascii=False)+'\n')
                print(json.dumps({'request_id':rid,'status':value.get('response',{}).get('status'),'elapsed_ms':value['elapsed_ms']}),flush=True)
                if value.get('response',{}).get('status')!='success':raise RuntimeError('Failure retained; remaining paired samples paused')
                rows.append(value);done[rid]=value

if __name__=='__main__':main()
