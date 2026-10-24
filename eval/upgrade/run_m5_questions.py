"""Resume successful real-model questions; keep attempts and latency, never assert billing savings."""
import json,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m5-questions-http','exec'))
out=ROOT/'datasets/m5_acceptance';fixtures=json.loads((out/'live.json').read_text(encoding='utf-8'));run=fixtures['run_id']
p=out/'questions.json';state=json.loads(p.read_text(encoding='utf-8')) if p.exists() else {'model':settings.LLM_MODEL,'cases':{}}
cases={
 'personal':dict(mode='personal_only',personal_knowledge_base_ids=[fixtures['scopes']['personal']['kb']]),
 'enterprise':dict(mode='enterprise_only',enterprise_knowledge_base_ids=[fixtures['scopes']['enterprise']['kb']]),
 'mixed':dict(mode='mixed',enterprise_knowledge_base_ids=[fixtures['scopes']['enterprise']['kb']],personal_knowledge_base_ids=[fixtures['scopes']['personal']['kb']])}
for label,selection in cases.items():
    prior=state['cases'].get(label,{})
    if prior.get('response',{}).get('status')=='success':continue
    query="Using the selected original documents, what revenue and net income did Meridian Bank report in 2025? Answer in English with citations and preserve the currency and units."
    start=time.perf_counter();status,response=call('alice','/chat',dict(query=query,source_selection=selection,session_id=run+'-qa-'+label,top_k=3))
    entry=dict(query=query,http_status=status,response=response,elapsed_ms=(time.perf_counter()-start)*1000)
    if prior:entry['previous_attempts']=[*prior.get('previous_attempts',[]),{k:v for k,v in prior.items() if k!='previous_attempts'}]
    state['cases'][label]=entry;p.write_text(json.dumps(state,indent=2),encoding='utf-8')
    print(json.dumps({'case':label,'http':status,'status':response.get('status') if isinstance(response,dict) else 'error','ms':entry['elapsed_ms']}),flush=True)
    assert status==200 and response.get('status')=='success'
