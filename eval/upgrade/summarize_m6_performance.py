"""Model-stratified summary; retained errors and retired segments remain visible."""
import json,hashlib,random,math,argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'datasets/m6_acceptance'
def quantile(values,q):
    values=sorted(values);x=(len(values)-1)*q;i=int(x)
    return values[i]+(values[min(i+1,len(values)-1)]-values[i])*(x-i)
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--model',required=True);args=parser.parse_args()
    rows=[json.loads(l) for l in (OUT/'performance_raw.jsonl').read_text(encoding='utf-8').splitlines()]
    latest={(r['model'],r['request_id']):r for r in rows};pairs={};incomplete=[]
    for r in latest.values():pairs.setdefault((r['model'],r['request_id'].rsplit('-',1)[0]),{})[r['mode']]=r
    groups={}
    for key,p in pairs.items():
        if set(p)!={'baseline','candidate'} or any(r.get('response',{}).get('status')!='success' for r in p.values()):incomplete.append(key);continue
        assert p['baseline']['model']==p['candidate']['model'],'Model mismatched pair'
        groups.setdefault(p['candidate']['model'],[]).append(p)
    summaries={}
    for model,items in groups.items():
        base=[p['baseline']['elapsed_ms'] for p in items];candidate=[p['candidate']['elapsed_ms'] for p in items]
        b95=quantile(base,.95);c95=quantile(candidate,.95);rng=random.Random(61023);ratios=[]
        for _ in range(10000):
            sampled=[rng.randrange(len(items)) for _ in items]
            ratios.append(quantile([candidate[i] for i in sampled],.95)/quantile([base[i] for i in sampled],.95))
        clusters={}
        for p in items:clusters.setdefault(p['candidate']['case_id'],[]).append(p)
        keys=sorted(clusters);cluster_ratios=[]
        for _ in range(10000):
            sampled=[p for _ in keys for p in clusters[keys[rng.randrange(len(keys))]]]
            cluster_ratios.append(quantile([p['candidate']['elapsed_ms'] for p in sampled],.95)/quantile([p['baseline']['elapsed_ms'] for p in sampled],.95))
        summaries[model]={'pairs':len(items),'baseline_p95_ms':b95,'candidate_p95_ms':c95,'p95_ratio':c95/b95,
            'paired_bootstrap_ratio_95CI':[quantile(ratios,.025),quantile(ratios,.975)],
            'case_cluster_bootstrap_ratio_95CI':[quantile(cluster_ratios,.025),quantile(cluster_ratios,.975)],'unique_questions':len(clusters),
            'point_threshold_passed':c95/b95<=1.15 and c95<=51907.03,
            'limitations':'Repeated questions are clustered; naive pair bootstrap is descriptive only, not independent production evidence.'}
    active=summaries.get(args.model,{})
    checks=[{'name':'all24-prespecified-pairs-completed-for-active-model','passed':active.get('pairs')==24 and not any(k[0]==args.model for k in incomplete)},
            {'name':'active-model-point-latency-threshold','passed':active.get('point_threshold_passed') is True}]
    review_path=OUT/'performance_source_review.json'
    review=json.loads(review_path.read_text(encoding='utf-8')) if review_path.exists() else {}
    checks.append({'name':'all48-current-model-responses-source-reviewed','passed':review.get('model')==args.model and review.get('baseline_correct')==24 and review.get('candidate_correct')==24 and review.get('raw_sha256')==hashlib.sha256((OUT/'performance_raw.jsonl').read_bytes()).hexdigest()})
    plan=json.loads((OUT/'performance-plan.json').read_text(encoding='utf-8'))
    changed={p:{'measured':h,'final':hashlib.sha256((ROOT/p).read_bytes()).hexdigest()} for p,h in plan['candidate_source_sha256'].items() if hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h}
    delta_path=OUT/'performance_source_delta.json'
    delta=json.loads(delta_path.read_text(encoding='utf-8')) if delta_path.exists() else {}
    checks.append({'name':'measured-online-source-preserved-or-reviewed-offline-only-delta','passed':not changed or (delta.get('passed') is True and delta.get('changed_files')==changed and delta.get('unit_receipt_sha256')==hashlib.sha256((OUT/'combined-offline-profile-final.xml').read_bytes()).hexdigest())})
    result={'protocol_sha256':hashlib.sha256((OUT/'frozen_protocol.json').read_bytes()).hexdigest(),'passed':all(c['passed'] for c in checks),'checks':checks,
            'active_release_model':args.model,'segments':summaries,'retired_models_eligible':False,'incomplete':incomplete,'attempts':len(rows),'retained_failed_attempts':sum(r.get('response',{}).get('status')!='success' for r in rows),
            'mixed_model_p95':None,'broad_release_eligible':False,'source_raw_sha256':hashlib.sha256((OUT/'performance_raw.jsonl').read_bytes()).hexdigest()}
    result['fact_citation_review_sha256']=hashlib.sha256(review_path.read_bytes()).hexdigest() if review_path.exists() else None
    result['fact_citation_noninferiority_2pp_demonstrated']=review.get('noninferiority_2pp_demonstrated',False)
    result['post_measurement_offline_delta']=delta if changed else None
    (OUT/'matched_performance.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
