"""Persist the explicit, source-reviewed first performance segment; no auto-grading."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'datasets/finance_en_v1/evaluation/runs/en_m0_performance_v9'
RATIONALES = {
    'EN-001-r1': 'AXP and NYSE are supported by the common-share registration row and Item 5.',
    'EN-013-r1': 'Cash 34704/13931, June 2023/2022 and millions are all in the balance-sheet citation.',
    'EN-029-r1': 'Total current assets 1250, December 2022 and millions match the cited balance sheet.',
    'EN-041-r1': '32309 is correct reported YTD profit; citation 2 supplies the reported row. Citation 1 is constant currency and does not establish the requested reported basis.',
    'EN-044-r1': 'CCA-CET1 issuer column and unique-identifier row support GB0005405286.',
    'EN-050-r1': 'Note worksheet title explicitly states 1.3.0 and October 2022.',
    'EN-053-r1': 'Both cited passages explicitly state 12 elements.',
    'EN-056-r1': 'Introduction explicitly lists all four requested recommendation areas; table of contents is secondary context.',
    'EN-059-r1': 'Overview explicitly states 22 banks licensed at the time of the report.',
    'EN-062-r1': 'No answer or citations: provider returned HTTP 403 insufficient_quota. Failure is retained, not excluded from attempted requests.',
}
rows = [json.loads(line) for line in (RUN / 'performance_raw.jsonl').read_text(encoding='utf8').splitlines()]
assert {r['request_id'] for r in rows} == RATIONALES.keys(), 'Review applies only to this exact segment'
review = {}
for row in rows:
    rid = row['request_id']
    review[rid] = {
        'answer_correct': rid != 'EN-062-r1',
        'rationale': RATIONALES[rid],
        'reviewer': 'Codex, user-delegated source and answer review',
        'record_sha256': hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest(),
    }
path = RUN / 'performance_adjudications.json'
assert not path.exists(), 'Never overwrite an existing review'
path.write_text(json.dumps(review, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
