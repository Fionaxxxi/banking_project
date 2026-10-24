from pathlib import Path
import json,time,hashlib
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-quality-helpers','exec'))
run='m4-20261023-a';out=ROOT/'datasets/m4_acceptance';p=out/'semantic_reviews.json';reviews=json.loads(p.read_text());a=json.loads((out/'automatic-event.json').read_text());d=a['draft'];bid=d['build_id']
rationale='Read the four new claims and retained claims: the UK reporting period is explicitly 2023, with source-local identity distinct from 2025 UK and 2024 US. Reporting-period definition and financial-statement text are exact extracts; no timeless numerical assertion or speculative entity merge. Seven unchanged page hashes retained.'
reviews['automatic-final']=dict(build_id=bid,draft_sha256=hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest(),passed=True,rationale=rationale,review_authority='User-delegated Codex semantic/source review');p.write_text(json.dumps(reviews,indent=2)+'\n')
expect('automatic-explicit-review',call('alice',f'/wiki/builds/{bid}/review',dict(expected_input_hash=d['input_hash'],decision='approve',reason=rationale)),200)
expect('automatic-explicit-publish',call('alice',f'/wiki/builds/{bid}/publish',dict(expected_generation=2)),200)
# Ten sequential, model-free samples per scope. These are workflow timings, not tail guarantees.
source=json.loads((out/'real-builds.json').read_text());basecall=call;enterprise=False
def call(actor,*args,**kwargs):
 if actor=='alice' and enterprise:kwargs['admin']=True
 return basecall(actor,*args,**kwargs)
measure={}
for scope,e in source['scopes'].items():
 enterprise=scope=='enterprise';times=[]
 for i in range(10):
  t=time.perf_counter();x=call('alice',f'/wiki/search?knowledge_base_id={e["kb"]}&query=LCR');search_ms=round((time.perf_counter()-t)*1000,2)
  assert x[0]==200 and x[1]['count']==1
  t=time.perf_counter();x=call('alice','/wiki/builds',dict(knowledge_base_id=e['kb'],idempotency_key=scope+'-timing-'+str(i),remote_processing_allowed=True));reuse_ms=round((time.perf_counter()-t)*1000,2)
  assert x[0]==202 and x[1]['reused']
  times.append(dict(search_ms=search_ms,reuse_ms=reuse_ms))
 assert max(max(x.values()) for x in times)<5000
 measure[scope]=times
(out/'performance.json').write_text(json.dumps(dict(samples=measure,provider_calls=0,passed=True,limits_ms=5000,interpretation='Ten serial samples per scope; bounded offline workflow timings, no general tail-latency or RAG-answer claim.'),indent=2))
print(json.dumps(dict(passed=len(checks),timing_samples=20)))
