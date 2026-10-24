"""Keep latest attempts and explicit reviews; never discard a newer failure."""
import json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];base=ROOT/'datasets/finance_en_v1/evaluation/runs'
out=base/'en_m0_acceptance_current';out.mkdir(exist_ok=True)
selected={};reviews={};lineage={}
for name in ('en_native_v4','en_m0_repair_v5','en_m0_repair_v6','en_m0_repair_v7','en_m0_repair_v8','en_m0_repair_v10','en_m0_repair_v11'):
    folder=base/name
    judgments=json.loads((folder/'adjudications.json').read_text(encoding='utf8'))
    for number,line in enumerate((folder/'quality_raw.jsonl').read_text(encoding='utf8').splitlines(),1):
        row=json.loads(line);cid=row['case_id']
        assert cid in judgments,(name,cid)
        selected[cid]=row;reviews[cid]=judgments[cid]
        lineage[cid]={'round':name,'line_one_based':number,'record_sha256':hashlib.sha256(line.encode('utf8')).hexdigest(),
            'raw_sha256':hashlib.sha256((folder/'quality_raw.jsonl').read_bytes()).hexdigest(),
            'adjudications_sha256':hashlib.sha256((folder/'adjudications.json').read_bytes()).hexdigest()}
assert len(selected)==60 and all(row.get('model') in {'glm-5.3','MiniMax-M2.5'} for row in selected.values())
(out/'quality_raw.jsonl').write_text(''.join(json.dumps(selected[cid],ensure_ascii=False)+'\n' for cid in sorted(selected)),encoding='utf8')
(out/'adjudications.json').write_text(json.dumps(reviews,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
(out/'selection_lineage.json').write_text(json.dumps({'mode':'retained valid records plus targeted failure and affected-location retests, explicitly requested by user','selection':'Latest attempt, including any failure, always supersedes previous attempt; no best-of selection','records':lineage,'uniform_snapshot_experiment':False,'holdout_executed':0},indent=2)+'\n',encoding='utf8')
for name in ('performance_adjudications.json','performance_attempt_adjudications.json','performance_warmup_excluded.json','runtime_snapshot.json'):
    source=base/'en_m0_performance_v9'/name
    if source.exists():(out/name).write_bytes(source.read_bytes())
performance=base/'en_m0_performance_v9/performance_raw.jsonl'
if performance.exists():
    (out/'performance_attempts.jsonl').write_bytes(performance.read_bytes())
    latest={};attempt_lineage={}
    for number,line in enumerate(performance.read_text(encoding='utf8').splitlines(),1):
        row=json.loads(line);rid=row['request_id'];latest[rid]=row
        attempt_lineage.setdefault(rid,[]).append({'line_one_based':number,'record_sha256':hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest(),
            'model':row['model'],'runtime_profile':row['runtime_profile'],'api_status':row.get('response',{}).get('status','error')})
    (out/'performance_raw.jsonl').write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in latest.values()),encoding='utf8')
    (out/'performance_selection_lineage.json').write_text(json.dumps({'selection':'Latest attempt for each prespecified request always supersedes earlier attempts, including newer failures; all earlier attempts retained separately',
        'all_attempts_sha256':hashlib.sha256(performance.read_bytes()).hexdigest(),'requests':attempt_lineage},indent=2)+'\n',encoding='utf8')
print('Assembled',len(selected),'latest attempts with exact source-record lineage')
