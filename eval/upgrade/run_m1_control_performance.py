"""Real existing-service baseline. Resume completed requests without replacing results."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import time
import urllib.error
import urllib.request

ROOT=Path('/app')
BASE=ROOT/'datasets/finance_en_v1/evaluation'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    import jwt
    parser=argparse.ArgumentParser()
    parser.add_argument('--phase',choices=['performance'],required=True)
    parser.add_argument('--resume-profile-change', action='store_true', help='Append a disclosed model/config segment; retain all existing responses')
    parser.add_argument('--retry-request-id', action='append', default=[], help='Append a new attempt for an explicitly failed request; never overwrite history')
    parser.add_argument('--accept-source-change', action='append', default=[], choices=['agent/agent/query/understanding.py','toolset/tool_layer/search_tool.py','toolset/retrieval/reranker.py','agent/agent/runtime/runner.py'], help='Disclose an intentional targeted repair when resuming')
    args=parser.parse_args()
    assert not args.accept_source_change or args.resume_profile_change
    source_changes={}
    additional_sources={p:digest(ROOT/p) for p in ('agent/app.py','agent/agent/query/financial_constraints.py')}
    readiness=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for attempt in range(30):
        try:
            with readiness.open('http://127.0.0.1:8000/ready',timeout=2) as response:
                if response.status==200:break
        except (OSError,urllib.error.URLError):pass
        time.sleep(2)
    else:raise RuntimeError('Agent not ready; no evaluation requests sent')
    benchmark=BASE/'benchmark_v1.json'
    assert digest(benchmark)==(BASE/'benchmark_v1.sha256').read_text().strip()
    dataset=json.loads(benchmark.read_text())
    cases=[c for c in dataset['cases'] if c['split']=='development']
    assert len(cases)==60
    out=BASE/'runs/en_m1_control_minimax'
    out.mkdir(parents=True,exist_ok=True)
    # Whitelist only: never persist API credentials, JWT secrets, or provider endpoint.
    keys=['LLM_MODEL','QUERY_PREPARATION_MODEL','ANSWER_FAST_MODEL','ANSWER_COMPLETENESS_MODEL','ANSWER_FAST_MODEL_THINKING','ANSWER_COMPLETENESS_MODEL_THINKING',
        'LOCAL_EMBEDDING_MODEL_PATH','INTENT_EMBEDDING_MODEL_PATH','RETRIEVAL_BACKEND','DEFAULT_RETRIEVAL_MODE',
        'RERANK_ENABLED','RERANK_PROVIDER','RERANK_TOP_N','RERANK_MODEL_PATH','RERANK_MODEL_MANIFEST','RERANK_FAIL_OPEN','QUERY_REWRITE_ENABLED','LLM_TEMPERATURE','LLM_MAX_TOKENS','LLM_TIMEOUT',
        'LLM_MAX_CONCURRENCY','OMP_NUM_THREADS','MKL_NUM_THREADS','LONG_TERM_MEMORY_ENABLED']
    snapshot=out/'runtime_snapshot.json'
    if not snapshot.exists():
        sources=['agent/agent/runtime/runner.py','agent/agent/agent.py','agent/agent/config/settings.py',
            'toolset/tool_layer/search_tool.py','data-pipeline/parsers/xlsx_parser.py',
            'eval/upgrade/run_m1_control_performance.py','agent/agent/query/understanding.py','agent/agent/query/preparation.py','agent/agent/query/unified.py','data-pipeline/parsers/pdf_parser.py','data-pipeline/pipeline/chunker.py','agent/agent/schemas/chat.py','agent/agent/schemas/retrieval.py','agent/agent/schemas/tool_execution.py','agent/agent/tools/executor.py','agent/agent/formatter/answer_formatter.py','agent/agent/prompt/templates.py','datasets/finance_en_v1/repairs/native_preservation_v2/reranker_assets.json','toolset/retrieval/financial_metrics.py','toolset/tool_layer/business_tools.py','toolset/retrieval/bm25_index.py','toolset/retrieval/reranker.py','toolset/retrieval/english_analyzer.py','toolset/tool_layer/registry.py','deploy/docker-compose.finance-en.yml']
        snapshot.write_text(json.dumps(dict(created_at=datetime.now(timezone.utc).isoformat(),
            benchmark_sha256=digest(benchmark),source_manifest_sha256=dataset['source_manifest_sha256'],
            environment={k:os.getenv(k) for k in keys},python=platform.python_version(),machine=platform.machine(),
            logical_cpu_count=os.cpu_count(),code_sha256={p:digest(ROOT/p) for p in sources},
            service='existing deploy-agent-1; real PostgreSQL/Milvus/BM25; real configured provider',
            quality_concurrency=2,performance_concurrency=1,provider_model_alias_immutable=False),indent=2))
    else:
        frozen=json.loads(snapshot.read_text())
        assert frozen['benchmark_sha256']==digest(benchmark)
        for path,hash_value in frozen['code_sha256'].items():
            actual=digest(ROOT/path)
            if actual!=hash_value:
                assert args.resume_profile_change and (path=='eval/upgrade/run_m1_control_performance.py' or path in args.accept_source_change),path
                source_changes[path]={'frozen_sha256':hash_value,'current_sha256':actual}
    raw=out/(args.phase+'_raw.jsonl')
    previous=[json.loads(line) for line in raw.read_text().splitlines()] if raw.exists() else []
    done={r['request_id'] for r in previous}
    if args.phase=='quality':
        old=BASE/'runs/en_m0_repair_v7'
        reviews=json.loads((old/'adjudications.json').read_text())
        prior_rows=[json.loads(line) for line in (old/'quality_raw.jsonl').read_text().splitlines()]
        affected={r['case_id'] for r in prior_rows if any(':table:' in x.get('chunk_id','') and not x.get('page_start') for x in r.get('response',{}).get('citations',[]))}
        tasks=[(c['id'],c,0) for c in cases if c['id'] in reviews and not (reviews[c['id']]['answer_correct'] and reviews[c['id']]['passage_supports_all_requested_facts'])]
        assert len(tasks)==1
        (out/'selection.json').write_text(json.dumps({'rule':'Only prior failed or unavailable cases; retain all prior passing cases','case_ids':[t[0] for t in tasks],'prior_adjudications_sha256':digest(old/'adjudications.json')},indent=2))
    else:
        # Prespecified balanced workload, all from development. No quality-driven selection.
        selected=['EN-001','EN-013','EN-029','EN-041','EN-044','EN-050','EN-053','EN-056','EN-059','EN-062','EN-063','EN-065']
        mapping={c['id']:c for c in cases}
        tasks=[(f'{cid}-r{r}',mapping[cid],r) for r in (1,2) for cid in selected]
    now=int(time.time())
    claims=dict(sub='english-baseline-evaluator',tenant_id='default',roles=['analyst'],permissions=['read','search','research'],iat=now,exp=now+14400)
    for claim,key in [('iss','JWT_ISSUER'),('aud','JWT_AUDIENCE')]:
        if os.getenv(key):claims[claim]=os.environ[key]
    def call(task):
        rid,c,repeat=task
        identity=dict(claims,sub=f'english-baseline-{args.phase}-{rid}-{now}')
        token=jwt.encode(identity,os.environ['JWT_SECRET'],algorithm='HS256')
        started=time.perf_counter()
        record=dict(request_id=rid,case_id=c['id'],format=c['format'],repeat=repeat,
            model=os.getenv('LLM_MODEL'),runtime_profile=profile_name,
            started_at=datetime.now(timezone.utc).isoformat())
        prior=[r for r in previous if r['request_id']==rid]
        record['attempt']=len(prior)+1
        if prior:
            record['supersedes_record_sha256']=hashlib.sha256(json.dumps(prior[-1],sort_keys=True).encode()).hexdigest()
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        # Absent facts are explicitly scoped to the nominated original; positives search all sources.
        body=dict(query=c['query'],top_k=5,retrieval_mode='hybrid',
            session_id=f'en-m0-repair-v8-{args.phase}-{rid}-{now}')
        if not c['answerable']:body['filters']={'doc_ids':c['expected_doc_ids']}
        request=urllib.request.Request('http://127.0.0.1:8000/api/chat',data=json.dumps(body).encode(),
            headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        try:
            with opener.open(request,timeout=180) as response:
                record.update(http_status=response.status,response=json.load(response))
        except urllib.error.HTTPError as exc:
            record.update(http_status=exc.code,error=exc.read().decode(errors='replace'))
        except Exception as exc:record['error']=f'{type(exc).__name__}: {exc}'
        record['elapsed_ms']=round((time.perf_counter()-started)*1000,2)
        return record
    assert set(args.retry_request_id)<=done,'Retry identifiers must already have a retained attempt'
    pending=[t for t in tasks if t[0] not in done or t[0] in args.retry_request_id]
    profile_name=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    profile_dir=out/'resume_profiles';profile_dir.mkdir(exist_ok=True)
    (profile_dir/(profile_name+'.json')).write_text(json.dumps(dict(
        created_at=datetime.now(timezone.utc).isoformat(),environment={k:os.getenv(k) for k in keys},
        phase=args.phase,previous_records=len(previous),remaining_request_ids=[t[0] for t in pending],
        explicit_retry_request_ids=args.retry_request_id,disclosed_source_changes=source_changes,
        additional_source_sha256=additional_sources,
        code_sha256={p:digest(ROOT/p) for p in sources} if not snapshot.exists() else {p:digest(ROOT/p) for p in json.loads(snapshot.read_text())['code_sha256']},
        authorization='User requested MiniMax-M2.5, continuation of remaining questions, and repair until M0 passes; prior attempts retained.'
    ),indent=2))
    print(f'{args.phase}: {len(done)} already recorded, {len(pending)} pending',flush=True)
    if args.phase=='performance' and not done:
        warm=call(('warmup-excluded',cases[0],0))
        (out/'performance_warmup_excluded.json').write_text(json.dumps(warm,ensure_ascii=False,indent=2))
    with raw.open('a',encoding='utf-8') as stream,ThreadPoolExecutor(max_workers=2 if args.phase=='quality' else 1) as pool:
        todo=iter(pending);futures=set();blocked=False
        for _ in range(2 if args.phase=='quality' else 1):
            task=next(todo,None)
            if task:futures.add(pool.submit(call,task))
        while futures:
            finished,futures=wait(futures,return_when=FIRST_COMPLETED)
            for future in finished:
                result=future.result()
                stream.write(json.dumps(result,ensure_ascii=False)+'\n');stream.flush()
                done.add(result['request_id'])
                status=result.get('response',{}).get('status',result.get('http_status','error'))
                print(json.dumps(dict(phase=args.phase,completed=len(done),total=len(tasks),case=result['case_id'],
                    status=status,seconds=round(result['elapsed_ms']/1000,2))),flush=True)
                blocked=blocked or status=='llm_error' or 'error' in result
                task=next(todo,None) if not blocked else None
                if task:futures.add(pool.submit(call,task))
    print('Recorded responses retained; '+('provider/transport failure paused remaining requests.' if blocked else 'semantic and citation review required.'),flush=True)


if __name__=='__main__':main()
