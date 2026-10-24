"""Resumable real business HTTP regression and once-consumed M6 holdout."""
import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
import urllib.request
import urllib.error

ROOT=Path(__file__).resolve().parents[2]
for folder in ('agent','data-persistence','toolset','data-pipeline'):
    sys.path.insert(0,str(ROOT/folder))

def main():
    import jwt
    from agent.authz.store import permission_store
    parser=argparse.ArgumentParser()
    parser.add_argument('--split',choices=['development','holdout'],required=True)
    parser.add_argument('--retry',action='append',default=[])
    parser.add_argument('--model',default='qwen3.7-max')
    parser.add_argument('--fresh-holdout',action='store_true')
    parser.add_argument('--supplemental-case',action='append',default=[])
    args=parser.parse_args()
    assert not args.fresh_holdout or args.split=='holdout'
    protocol_path=ROOT/('datasets/m6_acceptance/repair_protocol.json' if args.fresh_holdout else 'datasets/m6_acceptance/frozen_protocol.json')
    protocol=json.loads(protocol_path.read_text(encoding='utf-8'))
    benchmark=ROOT/('datasets/m6_acceptance/holdout_v2.json' if args.fresh_holdout else 'datasets/finance_en_v1/evaluation/benchmark_v1.json')
    assert hashlib.sha256(benchmark.read_bytes()).hexdigest()==protocol['benchmark_sha256']
    assert not protocol['prior_holdout_exposures'], 'Reserved holdout has prior exposure; new protocol required'
    cases=[c for c in json.loads(benchmark.read_text(encoding='utf-8'))['cases']
           if c['split']==args.split and c['id']!='EN-066']
    if args.supplemental_case:
        assert args.split=='development' and not args.fresh_holdout
        assert all(key not in protocol['development_case_ids'] for key in args.supplemental_case)
        cases=[c for c in json.loads(benchmark.read_text(encoding='utf-8'))['cases'] if c['id'] in args.supplemental_case and c['split']=='development']
        assert len(cases)==len(set(args.supplemental_case))
    out=ROOT/'datasets/m6_acceptance';out.mkdir(exist_ok=True)
    label='fresh_holdout' if args.fresh_holdout else args.split
    if args.supplemental_case:label='supplemental'
    raw=out/(label+'_raw.jsonl')
    rows=[json.loads(line) for line in raw.read_text(encoding='utf-8').splitlines()] if raw.exists() else []
    latest={r['case_id']:r for r in rows}
    reviewed={}
    review_path=out/(label+'_source_review.json')
    if review_path.exists():reviewed=json.loads(review_path.read_text(encoding='utf-8')).get('reviews',{})
    def verified_failure(key):
        if key not in latest:return False
        status=latest[key].get('response',{}).get('status')
        case=next(c for c in cases if c['id']==key)
        if status not in ({'success'} if case['answerable'] else {'success','no_evidence','no_relevant_context'}):return True
        verdict=reviewed.get(key,{})
        return (verdict.get('record_sha256')==hashlib.sha256(json.dumps(latest[key],sort_keys=True).encode()).hexdigest()
                and (verdict.get('answer_correct') is False or verdict.get('passage_supports_all_requested_facts') is False
                     or verdict.get('all_citations_accurate') is False))
    assert all(verified_failure(key) for key in args.retry),'Only hash-bound reviewed failures or failed transports may be retried'
    profile={key:os.getenv(key) for key in ['LLM_MODEL','LLM_ENABLE_THINKING','RETRIEVAL_BACKEND',
        'KNOWLEDGE_V2_ENABLED','KNOWLEDGE_CATALOG_REQUIRED','KNOWLEDGE_WIKI_ENTERPRISE_ONLINE',
        'KNOWLEDGE_WIKI_PERSONAL_ONLINE','KNOWLEDGE_MEMORY_V5_ENABLED','KNOWLEDGE_RESEARCH_V5_ENABLED']}
    assert profile['LLM_MODEL']==args.model
    profile['source_sha256']={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()
        for path in ['agent/agent/runtime/runner.py','toolset/retrieval/financial_metrics.py','toolset/tool_layer/search_tool.py','toolset/tool_layer/business_tools.py']}
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1:8000/ready',timeout=10) as response:
        assert json.load(response)['status']=='ready'
    for case in cases:
        if case['id'] in latest and case['id'] not in args.retry:
            continue
        now=int(time.time());user='m6-'+args.split+'-'+case['id']+'-'+str(now)
        permission_store.upsert_user(user,'M6 isolated evaluation principal',tenant_id='default')
        claims=dict(sub=user,tenant_id='default',roles=['analyst','web_session'],permissions=['read','search','research'],iat=now,exp=now+3600)
        for claim,env in [('iss','JWT_ISSUER'),('aud','JWT_AUDIENCE')]:
            if os.getenv(env):claims[claim]=os.environ[env]
        token=jwt.encode(claims,os.environ['JWT_SECRET'],algorithm='HS256')
        body=dict(query=case['query'],top_k=5,retrieval_mode='hybrid',session_id=user)
        if not case['answerable']:body['filters']={'doc_ids':case['expected_doc_ids']}
        request=urllib.request.Request('http://127.0.0.1:8000/api/chat',data=json.dumps(body).encode(),
            headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        record=dict(case_id=case['id'],attempt=sum(r['case_id']==case['id'] for r in rows)+1,
                    started_at=datetime.now(timezone.utc).isoformat(),runtime=profile,
                    protocol_sha256=hashlib.sha256(protocol_path.read_bytes()).hexdigest())
        if case['id'] in latest:
            record['supersedes_record_sha256']=hashlib.sha256(json.dumps(latest[case['id']],sort_keys=True).encode()).hexdigest()
        started=time.monotonic()
        try:
            with opener.open(request,timeout=180) as response:
                record.update(http_status=response.status,response=json.load(response))
        except urllib.error.HTTPError as exc:
            record.update(http_status=exc.code,error=exc.read().decode(errors='replace'))
        except Exception as exc:
            record['error']=type(exc).__name__+': '+str(exc)
        record['elapsed_ms']=round((time.monotonic()-started)*1000,2)
        with raw.open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(record,ensure_ascii=False)+'\n')
        print(json.dumps({'case':case['id'],'status':record.get('response',{}).get('status',record.get('http_status')),
                          'elapsed_ms':record['elapsed_ms']}),flush=True)
        allowed={'success'} if case['answerable'] else {'success','no_evidence','no_relevant_context'}
        if record.get('response',{}).get('status') not in allowed:
            raise RuntimeError('Model/transport failure retained; remaining requests paused')

if __name__=='__main__':
    main()
