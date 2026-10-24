"""Explicit review of five filter-repair attempts, including a remaining basis error."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
RUN=ROOT/'datasets/finance_en_v1/evaluation/runs/en_m0_performance_v9'
verdicts={
    'EN-062-r1':(True,'README introduction, Purpose and training passages support the transaction-lifecycle blueprint, product/trade/event standardization and machine-executable reporting.'),
    'EN-001-r2':(True,'Actual common-share registration row explicitly provides AXP and New York Stock Exchange.'),
    'EN-041-r2':(False,'32309 is numerically correct but the sole citation is explicitly Constant currency; it does not establish the requested reported basis. Requires deterministic reporting-basis repair, not a chance retry.'),
    'EN-053-r2':(True,'Executive-summary passage explicitly distills the considerations into 12 elements.'),
    'EN-059-r2':(True,'Original Overview passage states 22 banks licensed by the Central Bank at the time of the report.'),
}
rows=[json.loads(line) for line in (RUN/'performance_raw.jsonl').read_text(encoding='utf8').splitlines()][24:29]
assert len(rows)==5 and {r['request_id'] for r in rows}==verdicts.keys()
path=RUN/'performance_adjudications.json';reviews=json.loads(path.read_text(encoding='utf8'))
for row in rows:
    rid=row['request_id'];correct,rationale=verdicts[rid]
    reviews[rid]={'answer_correct':correct,'rationale':rationale,'reviewer':'Codex, user-delegated source and answer review',
        'record_sha256':hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()}
path.write_text(json.dumps(reviews,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
(RUN/'adjudication_history/after-filter-repair.json').write_bytes(path.read_bytes())
