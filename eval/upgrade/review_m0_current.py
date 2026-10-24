"""Render review packets and aggregate explicit Codex adjudications, not keyword grades."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'datasets/finance_en_v1/evaluation'
RUN=BASE/'runs/en_m0_acceptance_current'


def read_rows(path):return [json.loads(l) for l in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def stats(values):
    if not values:return None
    s=sorted(values)
    return dict(n=len(s),mean_ms=round(sum(s)/len(s),2),min_ms=s[0],max_ms=s[-1],
        p50_ms=s[math.ceil(.50*len(s))-1],p95_ms=s[math.ceil(.95*len(s))-1],percentile_method='nearest_rank')


def main():
    p=argparse.ArgumentParser();p.add_argument('--packet',action='store_true');p.add_argument('--phase',choices=['quality','performance'],default='quality');p.add_argument('--from-id',type=int,default=1);p.add_argument('--to-id',type=int,default=80);args=p.parse_args()
    benchmark=BASE/'benchmark_v1.json'
    assert hashlib.sha256(benchmark.read_bytes()).hexdigest()==(BASE/'benchmark_v1.sha256').read_text().strip()
    cases={c['id']:c for c in json.loads(benchmark.read_text(encoding='utf-8'))['cases']}
    sources={r['id']:r['source_url'] for r in json.loads((ROOT/'datasets/finance_en_v1/manifest.json').read_text(encoding='utf-8'))['records']}
    raw=read_rows(RUN/'quality_raw.jsonl')
    if args.packet:
        packet_rows=raw if args.phase=='quality' else read_rows(RUN/'performance_raw.jsonl')
        for r in sorted(packet_rows,key=lambda r:r['request_id']):
            if not args.from_id<=int(r['case_id'][3:])<=args.to_id:continue
            c=cases[r['case_id']];b=r.get('response',{})
            print('\n'+r['request_id']+' '+c['query']+'\nGOLD: '+c['reference_answer']+'\nSTATUS: '+str(b.get('status',r.get('error')))+'\nANSWER: '+b.get('answer','')+'\nMESSAGE: '+b.get('message',''))
            numbers=re.findall(r'\d+(?:\.\d+)?',c['reference_answer'].replace(',',''))
            for i,cite in enumerate(b.get('citations',[]),1):
                snippet=cite.get('snippet','')
                # Full excerpt remains in raw; show both start and windows around gold scalars.
                windows=[]
                for n in numbers:
                    pattern=r'(?<!\d)'+re.escape(n)+r'(?!\d)'
                    match=re.search(pattern,snippet.replace(',',''))
                    if match:
                        text=snippet.replace(',','');windows.append(text[max(0,match.start()-180):match.end()+250])
                print(f'CITE {i} {cite["doc_id"]} {cite["chunk_id"]}\n'+snippet[:1100]+('\nSCALAR CONTEXT: '+' | '.join(windows) if windows else ''))
        return
    review_path=RUN/'adjudications.json'
    reviews=json.loads(review_path.read_text(encoding='utf-8')) if review_path.exists() else {}
    scored=[]
    for r in raw:
        cid=r['case_id']
        if cid not in reviews:continue
        c=cases[cid];v=reviews[cid];b=r.get('response',{});citations=b.get('citations',[])
        assert all(1<=i<=len(citations) for i in v['supporting_citation_indices']),cid
        text=b.get('answer') or b.get('message','')
        supported=len(v['supporting_citation_indices'])
        score=dict(case_id=cid,format=c['format'],category=c['category'],answerable=c['answerable'],
            eligible_for_primary=not v.get('excluded_from_primary',False),
            answer_correct=v['answer_correct'],passage_supports_all_requested_facts=v['passage_supports_all_requested_facts'],
            strict_grounded_correct=v['answer_correct'] and (not c['answerable'] or v['passage_supports_all_requested_facts']),
            cited_documents_correct=sum(x['doc_id'] in c['expected_doc_ids'] for x in citations),citation_count=len(citations),
            supporting_citation_count=supported,original_locator_returned=any(bool(x.get('page_start') or x.get('page_number') or x.get('page') or x.get('cell_range') or x.get('paragraph') or x.get('line_start')) for x in citations),
            coarse_sheet_locator_returned=any(':table:sheet:' in x.get('chunk_id','') for x in citations),
            source_urls_match_manifest=sum(x.get('source_url')==sources.get(x['doc_id']) for x in citations),
            english_response=bool(re.search('[A-Za-z]',text)) and not bool(re.search('[\u4e00-\u9fff]',text)),
            rationale=v['rationale'],reviewer='Codex direct source-based semantic review',http_status=r.get('http_status'),
            api_status=b.get('status'),elapsed_ms=r['elapsed_ms'])
        scored.append(score)
    def grouped(rows):
        pos=[s for s in rows if s['answerable']];neg=[s for s in rows if not s['answerable']]
        return dict(reviewed=len(rows),answerable=len(pos),unanswerable=len(neg),
            answer_correct=sum(s['answer_correct'] for s in rows),answerable_correct=sum(s['answer_correct'] for s in pos),
            correct_refusals=sum(s['answer_correct'] for s in neg),strict_grounded_correct=sum(s['strict_grounded_correct'] for s in rows),
            answerable_passage_grounded=sum(s['strict_grounded_correct'] for s in pos),
            citations=sum(s['citation_count'] for s in rows),correct_document_citations=sum(s['cited_documents_correct'] for s in rows),
            supporting_citations=sum(s['supporting_citation_count'] for s in pos),answerable_citations=sum(s['citation_count'] for s in pos),
            returned_structured_original_locators=sum(s['original_locator_returned'] for s in rows),
            worksheet_ids_in_chunk_ids=sum(s['coarse_sheet_locator_returned'] for s in rows),
            matching_source_urls=sum(s['source_urls_match_manifest'] for s in rows),
            english_responses=sum(s['english_response'] for s in rows))
    perf=read_rows(RUN/'performance_raw.jsonl')
    perf_review_path=RUN/'performance_adjudications.json'
    perf_reviews=json.loads(perf_review_path.read_text(encoding='utf-8')) if perf_review_path.exists() else {}
    # A verdict on an earlier attempt must never grade a newly retried response.
    perf_reviews={r['request_id']:perf_reviews[r['request_id']] for r in perf
        if perf_reviews.get(r['request_id'],{}).get('record_sha256')==hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest()}
    attempts=read_rows(RUN/'performance_attempts.jsonl') or perf
    attempts_review_path=RUN/'performance_attempt_adjudications.json'
    attempts_reviews=json.loads(attempts_review_path.read_text(encoding='utf8')) if attempts_review_path.exists() else []
    good=[r for r in perf if r.get('http_status')==200 and 'error' not in r]
    summary=dict(schema_version='finance.english_baseline_report.v1',benchmark_sha256=hashlib.sha256(benchmark.read_bytes()).hexdigest(),
        quality=dict(planned=60,recorded=len(raw),reviewed=len(scored),complete=len(raw)==len(scored)==60,
            overall=grouped([s for s in scored if s['eligible_for_primary']]),all_executed_including_quarantine=grouped(scored),
            quarantined_cases=[s['case_id'] for s in scored if not s['eligible_for_primary']],
            by_format={f:grouped([s for s in scored if s['format']==f and s['eligible_for_primary']]) for f in ('pdf','docx','xlsx','md')},
            rows=scored,api_status_counts=dict(Counter(r.get('response',{}).get('status','error') for r in raw))),
        performance=dict(planned=24,recorded=len(perf),complete=len(perf)==24,all_responses=stats([r['elapsed_ms'] for r in perf]),
            selection='Latest attempts per prespecified request; all previous failures and timings retained in performance_attempts.jsonl',
            models=dict(Counter(r['model'] for r in perf)),runtime_profiles=dict(Counter(r['runtime_profile'] for r in perf)),
            uniform_model_experiment=len({r['model'] for r in perf})==1,
            all_attempts=dict(recorded=len(attempts),latency=stats([r['elapsed_ms'] for r in attempts]),
                semantically_reviewed=len(attempts_reviews),answer_correct=sum(r['answer_correct'] for r in attempts_reviews),
                answer_incorrect=sum(not r['answer_correct'] for r in attempts_reviews),
                api_status_counts=dict(Counter(r.get('response',{}).get('status','error') for r in attempts)),
                models=dict(Counter(r['model'] for r in attempts)),
                failed_or_nonanswer_attempts=sum(r.get('response',{}).get('status')!='success' for r in attempts)),
            http_successes=stats([r['elapsed_ms'] for r in good]),transport_errors=len(perf)-len(good),
            api_status_counts=dict(Counter(r.get('response',{}).get('status','error') for r in perf)),
            semantically_reviewed=len(perf_reviews),
            correct_answer_latency=stats([r['elapsed_ms'] for r in perf if perf_reviews.get(r['request_id'],{}).get('answer_correct') is True]),
            incorrect_or_refused_answer_latency=stats([r['elapsed_ms'] for r in perf if perf_reviews.get(r['request_id'],{}).get('answer_correct') is False]),
            per_format={f:stats([r['elapsed_ms'] for r in perf if r['format']==f]) for f in ('pdf','docx','xlsx','md')},
            stage_timings={stage:stats([r['response']['performance_metrics'][stage] for r in good if isinstance(r.get('response',{}).get('performance_metrics',{}).get(stage),(int,float))]) for stage in ('agent_total_ms','query_understanding_ms','agent_runtime_ms','llm_total_ms')},
            note='Resumed serial local Agent + remote provider, including segment-start cold costs; 24 latest prespecified requests are exploratory, mixed-model and repair-segmented; API success is not answer correctness.'),
        holdout=dict(cases=20,executed=0,status='reserved'),retrieval_recall='not_measured: API does not expose all ranked accepted candidates; hit_rate is not gold recall',
        adjudication='Agent reviewed under user authorization; independent human review not claimed',m0_acceptance='not_implied_by_baseline')
    (RUN/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(quality=summary['quality']['overall'],performance=summary['performance']['all_responses'],unreviewed=[r['case_id'] for r in raw if r['case_id'] not in reviews]),ensure_ascii=False))


if __name__=='__main__':main()
