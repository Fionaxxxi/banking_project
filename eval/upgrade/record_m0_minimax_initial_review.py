"""Record explicit source reviews of the 14 remaining pre-repair requests."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
RUN=ROOT/'datasets/finance_en_v1/evaluation/runs/en_m0_performance_v9'
verdicts={
    'EN-063-r1':(True,'Purpose passage explicitly says interoperability and STP reduce reconciliation caused by variations in recording trade lifecycle events.'),
    'EN-065-r1':(True,'README directly names Goldman Sachs, ISDA and Governing Board approval in April 2021.'),
    'EN-001-r2':(False,'False absence: invented space American Express and type Form 10-K excluded the accessible report. Empty answer and citations.'),
    'EN-013-r2':(True,'Original balance-sheet page and matched cash row provide 34704/13931, 2023/2022 and millions.'),
    'EN-029-r2':(True,'Original balance-sheet page and total current assets row provide 1250 million at December 31 2022.'),
    'EN-041-r2':(False,'False absence: generated financial_data_pack type and hsbc space excluded the accessible workbook.'),
    'EN-044-r2':(True,'CCA-CET1 issuer and unique-identifier row provide the HSBC ordinary share ISIN GB0005405286.'),
    'EN-050-r2':(True,'Answer 1.3.0 / October 2022 is supported by the Note worksheet citation. The stats worksheet citation is irrelevant and is not treated as supporting.'),
    'EN-053-r2':(False,'False absence caused by invented fintech space filter. No answer or citation.'),
    'EN-056-r2':(True,'Introduction names institutional framework, consumer disclosure, business practices and dispute resolution.'),
    'EN-059-r2':(False,'False absence caused by invented Armenia Comparison with Good Practices space. No answer or citation.'),
    'EN-062-r2':(True,'README introduction supports the machine-readable and machine-executable blueprint across the transaction lifecycle; training passage supports products, trades and events.'),
    'EN-063-r2':(True,'Purpose passage supports reducing reconciliation by standardizing event recording across firms, solutions and platforms.'),
    'EN-065-r2':(True,'README explicitly names Goldman Sachs and ISDA and approval in April 2021.'),
}
rows=[json.loads(line) for line in (RUN/'performance_raw.jsonl').read_text(encoding='utf8').splitlines()][:24]
assert len(rows)==24 and {r['request_id'] for r in rows[10:]}==verdicts.keys()
path=RUN/'performance_adjudications.json'
old=json.loads(path.read_text(encoding='utf8'))
assert len(old)==10
history=RUN/'adjudication_history';history.mkdir(exist_ok=True)
(history/'glm-initial.json').write_bytes(path.read_bytes())
for row in rows[10:]:
    rid=row['request_id'];correct,rationale=verdicts[rid]
    old[rid]={'answer_correct':correct,'rationale':rationale,'reviewer':'Codex, user-delegated source and answer review',
              'record_sha256':hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()}
path.write_text(json.dumps(old,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
(history/'before-filter-repair.json').write_bytes(path.read_bytes())
