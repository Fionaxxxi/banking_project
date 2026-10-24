"""Record explicitly inspected basis/latency repairs and retain every attempt verdict."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
RUN=ROOT/'datasets/finance_en_v1/evaluation/runs/en_m0_performance_v9'
rows=[json.loads(line) for line in (RUN/'performance_raw.jsonl').read_text(encoding='utf8').splitlines()]
assert len(rows)==31 and [r['attempt'] for r in rows[29:]]==[3,4]
path=RUN/'performance_adjudications.json';reviews=json.loads(path.read_text(encoding='utf8'))
for row,label,rationale in zip(rows[29:],('basis-before-warmup','after-readiness-warmup'),(
    '32309 million for 31-Dec-24 YTD is supported by both reported original-context citations (2023 comparative 30348). Correct answer; 59420.60 ms timing remains a failed latency observation before readiness warmup repair.',
    '32309 million for 31-Dec-24 YTD is supported by the reported worksheet section, row and period/unit headers, with 30348 as the reported 2023 comparative. Original requested basis survives rewrite. Post-readiness repair elapsed 51159.19 ms; earlier slower attempts retained.',
)):
    assert row['request_id']=='EN-041-r2' and row['response']['status']=='success'
    reviews[row['request_id']]={'answer_correct':True,'rationale':rationale,'reviewer':'Codex, user-delegated source and answer review',
        'record_sha256':hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()}
    (RUN/'adjudication_history'/f'{label}.json').write_text(json.dumps(reviews,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
path.write_text(json.dumps(reviews,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
by_hash={}
for source in (RUN/'adjudication_history').glob('*.json'):
    for verdict in json.loads(source.read_text(encoding='utf8')).values():
        by_hash[verdict['record_sha256']]=verdict
all_reviews=[]
for row in rows:
    h=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
    assert h in by_hash,row['request_id']
    all_reviews.append({'request_id':row['request_id'],'model':row['model'],'runtime_profile':row['runtime_profile'],**by_hash[h]})
(RUN/'performance_attempt_adjudications.json').write_text(json.dumps(all_reviews,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
