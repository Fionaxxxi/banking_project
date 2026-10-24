"""Paired document-cluster bootstrap on the frozen development questions."""
import argparse,json,random,hashlib
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('candidate',type=Path);p.add_argument('output',type=Path);args=p.parse_args()
root=Path(__file__).resolve().parents[2];base=root/'datasets/finance_en_v1/evaluation'
old_path=base/'runs/en_baseline_v1/summary.json'
old=json.loads(old_path.read_text(encoding='utf8'));new=json.loads(args.candidate.read_text(encoding='utf8'))
cases={c['id']:c for c in json.loads((base/'benchmark_v1.json').read_text(encoding='utf8'))['cases']}
a={r['case_id']:r for r in old['quality']['rows'] if r['eligible_for_primary']}
b={r['case_id']:r for r in new['quality']['rows'] if r['eligible_for_primary']}
assert a.keys()==b.keys() and len(a)==59
groups={}
for cid in a:groups.setdefault(tuple(sorted(cases[cid]['expected_doc_ids'])),[]).append(cid)
clusters=list(groups.values());rng=random.Random(20261021)
def metrics(ids):
    delta=100*sum(int(b[i]['strict_grounded_correct'])-int(a[i]['strict_grounded_correct']) for i in ids)/len(ids)
    def precision(rows):
        pos=[rows[i] for i in ids if rows[i]['answerable']]
        count=sum(v['citation_count'] for v in pos)
        return 100*sum(v['supporting_citation_count'] for v in pos)/count if count else None
    x,y=precision(a),precision(b)
    return delta,None if x is None or y is None else y-x
samples=[metrics([i for cluster in rng.choices(clusters,k=len(clusters)) for i in cluster]) for _ in range(10000)]
def interval(column):
    values=sorted(s[column] for s in samples if s[column] is not None)
    return [values[int(.025*(len(values)-1))],values[int(.975*(len(values)-1))]]
report={'method':'paired percentile bootstrap; resample source-document clusters, retain all questions within sampled clusters','seed':20261021,'replicates':10000,'primary_cases':59,'clusters':len(clusters),'grounded_accuracy_delta_pp':metrics(list(a))[0],'grounded_accuracy_delta_ci95_pp':interval(0),'supporting_citation_precision_delta_pp':metrics(list(a))[1],'supporting_citation_precision_delta_ci95_pp':interval(1),'noninferiority_margin_pp':-2,'citation_noninferiority_pass':interval(1)[0]>=-2,'baseline_sha256':hashlib.sha256(old_path.read_bytes()).hexdigest(),'candidate_quality_sha256':hashlib.sha256(json.dumps(new['quality'],sort_keys=True).encode()).hexdigest(),'limitations':'Development regression after repairs and a generator change; not a holdout estimate or proof of model-only superiority.'}
args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8');print(json.dumps(report))
