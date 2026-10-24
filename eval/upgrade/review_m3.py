"""Print complete M2 answers for delegated review; aggregate explicit verdicts."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import re

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'datasets/finance_en_v1/evaluation'
RUN=BASE/'runs/en_m3_candidate_qwenmax'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def rows(p):return [json.loads(line) for line in p.read_text(encoding='utf-8').splitlines()]
def main():
    p=argparse.ArgumentParser();p.add_argument('--run-name',choices=['en_m3_candidate_qwenmax','en_m3_performance_qwen37preview','en_m3_control_qwen37preview_m2'],default='en_m3_candidate_qwenmax');p.add_argument('--phase',choices=['performance','quality'],default='quality');p.add_argument('--packet',action='store_true');p.add_argument('--compact',action='store_true',help='Render leading source context and gold-scalar windows; full source text remains in raw records');p.add_argument('--from-id',type=int,default=1);p.add_argument('--to-id',type=int,default=80);args=p.parse_args()
    assert sha(BASE/'benchmark_v1.json')==(BASE/'benchmark_v1.sha256').read_text().strip()
    cases={c['id']:c for c in read(BASE/'benchmark_v1.json')['cases']}
    run=BASE/'runs'/args.run_name
    raw=rows(run/(args.phase+'_raw.jsonl'))
    if args.packet:
        for r in {v["request_id"]:v for v in raw}.values():
            if not args.from_id<=int(r['case_id'][3:])<=args.to_id:continue
            case=cases[r['case_id']];body=r.get('response',{})
            print('\n'+r['request_id']+' '+case['query']+'\nGOLD: '+case['reference_answer']+'\nEXPECTED DOCS: '+str(case['expected_doc_ids'])+'\nSTATUS: '+str(body.get('status',r.get('error')))+'\nANSWER: '+body.get('answer','')+'\nMESSAGE: '+body.get('message',''))
            print('RECORD SHA256: '+hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest())
            for i,c in enumerate(body.get('citations',[]),1):
                text=c.get('snippet','')
                if args.compact:
                    plain=text.replace(',','');windows=[]
                    for number in re.findall(r'\d+(?:\.\d+)?',case['reference_answer'].replace(',','')):
                        match=re.search(r'(?<!\d)'+re.escape(number)+r'(?!\d)',plain)
                        if match:windows.append(plain[max(0,match.start()-150):match.end()+180])
                    text=text[:650]+('\nSCALAR CONTEXT:\n'+'\n'.join(dict.fromkeys(windows)) if windows else '')
                print(f'CITE {i} {c["doc_id"]} {c["chunk_id"]}\n'+text)
        return
    assert args.run_name=='en_m3_candidate_qwenmax'
    assert args.phase=='quality','Paired quality aggregation requires quality phase'
    reviews=read(RUN/'quality_adjudications.json');latest={r['request_id']:r for r in raw}
    expected={c['id'] for c in cases.values() if c['split']=='development' and c['id']!='EN-066'}
    assert set(latest)==set(reviews)==expected and len(expected)==59
    new={}
    for rid,r in latest.items():
        v=reviews[rid];cs=r.get('response',{}).get('citations',[])
        assert v['record_sha256']==hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest()
        indices=v['supporting_citation_indices'];assert len(indices)==len(set(indices)) and all(1<=i<=len(cs) for i in indices)
        assert v['rationale'].strip() and isinstance(v['answer_correct'],bool) and isinstance(v['passage_supports_all_requested_facts'],bool)
        new[rid]=dict(strict_grounded_correct=v['answer_correct'] and (not cases[rid]['answerable'] or v['passage_supports_all_requested_facts']),answerable=cases[rid]['answerable'],citation_count=len(cs),supporting_citation_count=len(indices))
    old_path=BASE/'runs/en_m2_candidate_qwen37/quality_adjudications.json'
    old_raw={r['request_id']:r for r in rows(BASE/'runs/en_m2_candidate_qwen37/quality_raw.jsonl')}
    old={rid:dict(strict_grounded_correct=v['answer_correct'] and (not cases[rid]['answerable'] or v['passage_supports_all_requested_facts']),answerable=cases[rid]['answerable'],citation_count=len(old_raw[rid].get('response',{}).get('citations',[])),supporting_citation_count=len(v['supporting_citation_indices'])) for rid,v in read(old_path).items()}
    assert set(old)==expected
    groups={}
    for rid in sorted(expected):groups.setdefault(tuple(sorted(cases[rid]['expected_doc_ids'])),[]).append(rid)
    clusters=list(groups.values());rng=random.Random(20261022)
    def metrics(ids):
        answer=100*sum(int(new[i]['strict_grounded_correct'])-int(old[i]['strict_grounded_correct']) for i in ids)/len(ids)
        def precision(rs):
            pos=[rs[i] for i in ids if rs[i]['answerable']];n=sum(r['citation_count'] for r in pos)
            return 100*sum(r['supporting_citation_count'] for r in pos)/n if n else 0
        return answer,precision(new)-precision(old)
    samples=[metrics([i for cluster in rng.choices(clusters,k=len(clusters)) for i in cluster]) for _ in range(10000)]
    def lower(k):return sorted(s[k] for s in samples)[249]
    result=dict(bootstrap_iterations=10000,seed=20261022,cluster_unit='source_document',clusters=len(clusters),primary_cases=59,
        answer_delta_pp=metrics(sorted(expected))[0],citation_precision_delta_pp=metrics(sorted(expected))[1],answer_ci_lower_pp=lower(0),citation_precision_ci_lower_pp=lower(1),
        baseline_path=str(old_path.relative_to(ROOT)),baseline_sha256=sha(old_path),input_sha256={p:sha(RUN/p) for p in ('quality_raw.jsonl','quality_adjudications.json')},
        limitations='Repaired development regression, M2 accepted final baseline includes disclosed historic provider changes. Not a holdout or model-only causal comparison.')
    (RUN/'paired_quality_report.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result))
if __name__=='__main__':main()
