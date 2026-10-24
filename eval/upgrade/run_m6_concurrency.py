"""Real HTTP stability across owner/tenant scopes; isolated fixtures only."""
import argparse,json,hashlib,re
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m6-concurrency-http','exec'))
run='m6-concurrency-20261023';out=ROOT/'datasets/m6_acceptance';statepath=out/'concurrency-state.json'
state=json.loads(statepath.read_text(encoding='utf-8')) if statepath.exists() else {'scopes':{},'checks':[]}
checks=state['checks'];basecall=call
specs={'alice':('alice','default','personal',187),'bob':('bob','default','personal',941),
       'tenant2':('alice','m6-isolated-tenant2','personal',309),'enterprise':('alice','default','enterprise',725)}

def save():statepath.write_text(json.dumps(state,indent=2),encoding='utf-8')
def mark(name,passed):checks.append({'name':name,'passed':bool(passed)});save();assert passed,name
def scope_call(spec):
    actor,tenant,scope,_=spec
    def wrapped(_actor,*args,**kwargs):
        kwargs.update(tenant=tenant,admin=scope=='enterprise')
        return basecall(actor,*args,**kwargs)
    return wrapped

def prepare():
    for label,spec in specs.items():
        actor,tenant,scope,value=spec;globals()['call']=scope_call(spec)
        try:
            entry=state['scopes'].setdefault(label,{})
            if 'kb' not in entry:
                entry['kb']=expect(label+'-library',call(actor,'/knowledge/libraries',
                    {'name':run+'-'+label,'source_scope':scope,'idempotency_key':label}),201)['knowledge_base_id'];save()
            if 'upload' not in entry:
                text=f'# Aster Bank\n\nAster Bank is fictional. In 2025, Aster Bank reported net income of USD {value} million.\n'
                entry['upload']=expect(label+'-upload',upload(entry['kb'],label+'-upload',text.encode(),filename='bank.md'),202);save()
            wait_job(entry['upload']['job_id'])
            entry['source']=expect(label+'-source',call(actor,'/knowledge/documents/'+entry['upload']['document_id']),200)['source'];save()
            if label in ['alice','bob']:
                if 'identical_upload' not in entry:
                    entry['identical_upload']=expect(label+'-identical-bytes-upload',upload(entry['kb'],label+'-identical',b'# Shared file\nIdentical bytes must retain separate owner authorization.\n',filename='identical.md'),202);save()
                wait_job(entry['identical_upload']['job_id'])
                other='bob' if label=='alice' else 'alice'
                expect(label+'-same-bytes-owner-isolation',basecall(other,'/knowledge/documents/'+entry['identical_upload']['document_id']),404)
        finally:globals()['call']=basecall
    plan=out/'concurrency-plan.json'
    if not plan.exists():
        plan.write_text(json.dumps({'model':settings.LLM_MODEL,'concurrency':[1,2,4],'repetitions':2,
            'requests_per_level':8,'total_requests':24,'scopes':{k:{'actor':v[0],'tenant':v[1],'scope':v[2],'expected_net_income_million':v[3]} for k,v in specs.items()},
            'protocol_sha256':hashlib.sha256((out/'frozen_protocol.json').read_bytes()).hexdigest(),
            'gates':['All24responses successful and grounded in exact selected source','No cross-owner or cross-tenant values or citations','All temporary objects/indexes eventually reclaimed'],
            'latency_policy':'Separate concurrency characterization; never pooled into serial paired p95.'},indent=2),encoding='utf-8')
    print(json.dumps({'prepared':len(state['scopes'])}))

def run_requests():
    raw=out/'concurrency_raw.jsonl';rows=[json.loads(l) for l in raw.read_text(encoding='utf-8').splitlines()] if raw.exists() else []
    done={r['request_id']:r for r in rows}
    def request(level,repeat,label):
        import time
        actor,tenant,scope,value=specs[label];entry=state['scopes'][label];rid=f'c{level}-r{repeat}-{label}'
        selection={'mode':scope+'_only',scope+'_knowledge_base_ids':[entry['kb']]}
        start=time.monotonic()
        try:
            code,body=basecall(actor,'/chat',{'query':'What was Aster Bank net income in 2025, in USD million? Cite the original.',
                'session_id':run+'-'+rid+'-a'+str(sum(r['request_id']==rid for r in rows)+1),'top_k':5,'retrieval_mode':'hybrid','source_selection':selection},tenant=tenant)
        except Exception as exc:
            code,body=0,{'error':type(exc).__name__+': '+str(exc)}
        answer=body.get('answer','') if isinstance(body,dict) else ''
        citations=body.get('citations',[]) if isinstance(body,dict) else []
        valid=(code==200 and body.get('status')=='success' and re.search(r'(?<!\d)'+str(value)+r'(?!\d)',answer)
               and citations and all(c.get('source')==entry['source'] for c in citations)
               and not any(re.search(r'(?<!\d)'+str(other[3])+r'(?!\d)',answer) for key,other in specs.items() if key!=label))
        return {'request_id':rid,'level':level,'repeat':repeat,'scope':label,'model':settings.LLM_MODEL,
                'attempt':sum(r['request_id']==rid for r in rows)+1,
                'http_status':code,'elapsed_ms':round((time.monotonic()-start)*1000,2),'response':body,'passed':bool(valid)}
    for level in [1,2,4]:
        pending=[(level,repeat,label) for repeat in [1,2] for label in specs if f'c{level}-r{repeat}-{label}' not in done or f'c{level}-r{repeat}-{label}' in args.retry]
        with ThreadPoolExecutor(max_workers=level) as pool:
            futures=[pool.submit(request,*item) for item in pending]
            for future in as_completed(futures):
                record=future.result()
                with raw.open('a',encoding='utf-8') as stream:stream.write(json.dumps(record)+'\n')
                print(json.dumps({k:record[k] for k in ['request_id','passed','elapsed_ms']}),flush=True)
        final=[json.loads(l) for l in raw.read_text(encoding='utf-8').splitlines()]
        latest={r['request_id']:r for r in final}
        assert all(r['passed'] for r in latest.values()),'Failure retained; remaining concurrency levels paused'

def cleanup():
    for label,spec in specs.items():
        if label not in state['scopes']:continue
        entry=state['scopes'][label];globals()['call']=scope_call(spec)
        try:
            result=expect(label+'-cleanup',call(spec[0],'/knowledge/libraries/'+entry['kb'],method='DELETE'),202)
            for job_id in result['job_ids']:wait_job(job_id)
            expect(label+'-deleted-denied',call(spec[0],'/knowledge/documents/'+entry['upload']['document_id']),404)
            entry['cleaned']=True;save()
        finally:globals()['call']=basecall
    print(json.dumps({'cleaned':sum(e.get('cleaned',False) for e in state['scopes'].values())}))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=['prepare','run','cleanup'],required=True);parser.add_argument('--retry',action='append',default=[]);args=parser.parse_args()
    if args.retry:
        previous={r['request_id']:r for r in map(json.loads,(out/'concurrency_raw.jsonl').read_text(encoding='utf-8').splitlines())}
        assert all(key in previous and not previous[key]['passed'] for key in args.retry),'Only failed requests may be retried'
    try:{'prepare':prepare,'run':run_requests,'cleanup':cleanup}[args.phase]()
    finally:save()
