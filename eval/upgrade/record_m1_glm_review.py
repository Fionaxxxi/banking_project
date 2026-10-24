"""Persist explicit passage adjudications; no automatic answer grading."""
import hashlib
import json
from pathlib import Path

RUN = Path(__file__).resolve().parents[2] / 'datasets/finance_en_v1/evaluation/runs/en_m1_candidate_v3'
VERDICTS = {
    'EN-041': (True, True, [1], 'Original Group income statement separates quarterly 2277 from YTD 32309 under 31-Dec-24; answer uses YTD.'),
    'EN-042': (True, True, [1], 'Worksheet context explicitly aligns quarterly 31-Dec-24 with profit before tax 2277.'),
    'EN-044': (True, True, [1, 2], 'Both CCA-CET1 contexts identify HSBC ordinary shares and GB0005405286.'),
    'EN-045': (True, True, [1], 'CCA-CET1 row 3 explicitly states English law for the identified HSBC instrument.'),
    'EN-047': (True, True, [1, 2], 'Cash charitable giving row in community contributions and regional total both show 94.7 under 2024 USD millions.'),
    'EN-048': (True, True, [1], 'Original worksheet headers align Asia Pacific cash charitable giving with 50.1 in 2024 USD millions.'),
    'EN-050': (True, True, [2], 'Note opening row explicitly states version 1.3.0 and October 2022. Stats chunk 644 does not support version/month and is not credited.'),
    'EN-051': (True, True, [1, 2], 'Both full snippets include AD_BE_v0001 row and tolerance 5000. Citation 1 matched row is v0027 but its full section context includes v0001; assessed complete context.'),
    'EN-053': (True, True, [1, 2], 'Both passages explicitly state 12 elements and policy framework.'),
    'EN-054': (True, True, [1, 2, 3, 4], 'Full Agenda passages explicitly disclaim specific policy advice and institutional work program and describe a high-level framework.'),
    'EN-056': (True, True, [1, 2], 'Action Plan introduction explicitly enumerates all four areas; context confirms Diagnostic Review basis and short-term high-priority actions.'),
    'EN-057': (True, True, [1], 'Institutional Framework explicitly identifies CBA as single regulator and supervisor and describes consumer protection mandate.'),
    'EN-058': (True, True, [1], 'Acknowledgements explicitly dates review January 2012 and workshop July 2012.'),
    'EN-061': (True, True, [1, 2], 'Full overview context states more than 62%; Table 2 totals support approximately 62.30% foreign-currency loans.'),
    'EN-062': (True, True, [1, 2, 3], 'Introduction defines lifecycle blueprint, Purpose describes digital processing standard, and training passage supports interoperability description.'),
    'EN-071': (True, True, [4], 'Source-bounded refusal of 2030 cash amount; historical cash-flow context supports temporal limit, unrelated equity excerpts not credited.'),
    'EN-074': (True, True, [1], 'Historical CVS income row gives 4149 and no 2030 amount; answer explicitly bounds refusal to supplied excerpts.'),
    'EN-075': (True, True, [1, 2], 'Cover notice explicitly identifies 4Q2024/FY2024 and supports refusing 2030 group PBT.'),
    'EN-079': (True, True, [1, 2, 3, 4, 5], 'All cited excerpts concern CDM governance, lifecycle standard, roadmap or participation and do not supply HSBC revenue; source-bounded refusal is correct.'),
    'EN-059': (True, True, [1], 'Overview explicitly reports 22 licensed banks.'),
    'EN-060': (True, True, [1], 'Resident deposit paragraph explicitly distinguishes AMD 38.9% and foreign currencies 61.1% at end 2011.'),
    'EN-063': (True, True, [1], 'Purpose explicitly connects interoperability and straight-through processing to reducing reconciliation of differing lifecycle records.'),
    'EN-065': (True, True, [1], 'SIG introduction explicitly names Goldman Sachs and ISDA and April 2021 approval.'),
    'EN-067': (True, True, [1], 'Workstream overview directly identifies inconsistent vendor templates, onboarding costs and common submission/return format.'),
    'EN-068': (False, False, [], 'Refusal direction is correct but exact August 17 date and whole-report absence claim are not established by the cited corporate-law excerpts.'),
    'EN-069': (True, True, [4], 'Refuses a 2030 amount and bounds answer to supplied historical excerpts; citation 4 explicitly identifies FY2022. Other passages do not independently establish the requested temporal scope.'),
    'EN-070': (True, True, [1], 'Historical income statement headers establish 2022/2021/2020 and the answer refuses FY2026.'),
    'EN-072': (True, True, [1, 2], 'Cash-flow statement and exhibit index explicitly identify three historical years, supporting source-bounded refusal of FY2030.'),
    'EN-073': (True, True, [1], 'Balance sheet explicitly identifies June 2023/2022 and cash 34704/13931; no invented 2030 amount.'),
    'EN-076': (True, True, [1, 2], 'Charitable Giving worksheet headers show 2024/2023/2022; answer refuses 2030 without inventing an amount.'),
    'EN-077': (True, True, [1], 'Technical rule row contains no current legal-status determination; answer correctly refuses to establish present applicability from this alone.'),
    'EN-078': (True, True, [], 'No relevant context; explicit source-bounded refusal with no fabricated financial result.'),
    'EN-080': (True, True, [1, 2, 3], 'Cited project background and SIG description concern governance and work streams, supporting refusal of an undisclosed FY2024 income amount.'),
}

def main():
    raw = [json.loads(line) for line in (RUN/'quality_raw.jsonl').read_text(encoding='utf-8').splitlines()]
    latest = {r['request_id']: r for r in raw}
    path = RUN/'quality_adjudications.json'
    reviews = json.loads(path.read_text(encoding='utf-8'))
    history_path = RUN/'quality_attempt_adjudications.json'
    history = json.loads(history_path.read_text(encoding='utf-8'))
    for rid, (correct, supported, indices, rationale) in VERDICTS.items():
        row = latest[rid]
        # This file records the reviewed pre-repair batch only. Never apply its
        # verdict to a later response merely because the request ID is equal.
        if rid in reviews:
            continue
        verdict = dict(record_sha256=hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest(), answer_correct=correct,
                       passage_supports_all_requested_facts=supported, supporting_citation_indices=indices, rationale=rationale)
        reviews[rid] = verdict
        if not any(v.get('record_sha256') == verdict['record_sha256'] for v in history):
            history.append(dict(request_id=rid, **verdict))
    path.write_text(json.dumps(reviews, indent=2), encoding='utf-8')
    history_path.write_text(json.dumps(history, indent=2), encoding='utf-8')
    print(f'{len(reviews)} distinct quality cases adjudicated; old attempt verdicts retained')

if __name__ == '__main__':
    main()
