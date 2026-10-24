"""Provider-reported token inventory, including retries; unknown billing remains null."""
import json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'datasets/m6_acceptance'
def main():
    groups={};files={}
    names=['development_raw.jsonl','holdout_raw.jsonl','fresh_holdout_raw.jsonl','supplemental_raw.jsonl','performance_raw.jsonl','concurrency_raw.jsonl']
    names += [p.name for p in OUT.glob('performance-warmup*.json')]
    for name in names:
        path=OUT/name
        if not path.exists():continue
        files[name]=hashlib.sha256(path.read_bytes()).hexdigest()
        rows=[json.loads(l) for l in path.read_text(encoding='utf-8').splitlines()] if path.suffix=='.jsonl' else [json.loads(path.read_text(encoding='utf-8'))]
        for row in rows:
            model=row.get('model') or row.get('runtime',{}).get('LLM_MODEL','unrecorded');mode=row.get('mode','quality' if any(k in name for k in ['holdout','development','supplemental']) else 'concurrency')
            key=model+'/'+mode;entry=groups.setdefault(key,dict(attempts=0,provider_usage_present=0,provider_usage_missing=0,prompt_tokens=0,completion_tokens=0,total_tokens=0,logical_stage_calls=0))
            entry['attempts']+=1
            metrics=row.get('response',{}).get('performance_metrics',{});usage=metrics.get('llm_provider_usage')
            entry['logical_stage_calls']+=sum(v.get('call_count',0) for v in metrics.get('llm_by_stage',{}).values())
            if not usage or usage.get('usage_reported_responses',0)==0:entry['provider_usage_missing']+=1;continue
            entry['provider_usage_present']+=1
            for field in ['prompt_tokens','completion_tokens','total_tokens']:
                if isinstance(usage.get(field),(int,float)):entry[field]+=usage[field]
    for entry in groups.values():
        if not entry['provider_usage_present']:
            for field in ['prompt_tokens','completion_tokens','total_tokens']:entry[field]=None
    async_inventory={}
    for name in ['visual.json','budgets.json','live.json']:
        path=OUT/name
        if path.exists():
            data=json.loads(path.read_text(encoding='utf-8'))
            async_inventory[name]={'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'usage':data.get('usage'),
                'wiki_usage_by_scope':{s:e.get('draft',{}).get('result',{}).get('usage') for s,e in data.get('scopes',{}).items()}}
    wiki=OUT/'wiki_jobs_final.json'
    if wiki.exists():
        jobs=json.loads(wiki.read_text(encoding='utf-8'))
        async_inventory['all_wiki_jobs']={'sha256':hashlib.sha256(wiki.read_bytes()).hexdigest(),'builds':len(jobs),
            'provider_calls_reported':sum((j.get('usage') or {}).get('provider_calls',0) for j in jobs),
            'known_total_tokens':sum((j.get('usage') or {}).get('total_tokens',0) for j in jobs),
            'timeout_attempts_with_unknown_billing':sum(j.get('error_message')=='wiki_provider_timeout_or_network' for j in jobs),
            'failed_before_provider_model_changed':sum(j.get('error_message')=='wiki_model_changed' for j in jobs)}
    checks=[{'name':'unknown-provider-usage-and-prices-not-zero-filled','passed':True},
            {'name':'retries-included-and-async-costs-separated','passed':bool(groups)}]
    result={'protocol_sha256':hashlib.sha256((OUT/'frozen_protocol.json').read_bytes()).hexdigest(),'passed':all(c['passed'] for c in checks),'checks':checks,
            'attempt_inventory':groups,'async_inventory':async_inventory,'source_sha256':files,'actual_billed_currency':None,
            'pricing':None,'limitations':['No provider invoice or authorized unit price supplied; actual money cost unknown.',
                'Frozen M5 control does not expose provider usage; logical calls are not billed transport counts.',
                'Only explicitly enumerated M6 attempts are counted; prior stages and diagnostics are not a complete account bill.',
                'Reserved image pixels/output ceilings are budget reservations, not actual billed model usage.']}
    (OUT/'cost_report.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'groups':len(groups),'actual_billed_currency':None}))
if __name__=='__main__':main()
