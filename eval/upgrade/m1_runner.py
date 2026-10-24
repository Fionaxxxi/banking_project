"""M1 evidence gate. Missing observations never imply a successful release."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'datasets/finance_en_v1/evaluation'
RUN = BASE / 'runs/en_m1_candidate_v3'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def contracts():
    sys.path.insert(0, str(ROOT / 'agent'))
    from agent.knowledge.models import SourceSelection, SourceRef, Dependency, AuthorizedManifest
    from agent.schemas.chat import ChatRequest, ChatResponse, CitationV2
    from agent.schemas.tool_execution import EvidenceV2
    from agent.schemas.query_plan import QueryPlan
    return {model.__name__: model.model_json_schema() for model in (
        SourceSelection, SourceRef, Dependency, AuthorizedManifest, ChatRequest,
        ChatResponse, CitationV2, EvidenceV2, QueryPlan)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=['M1'], default='M1')
    parser.add_argument('--run-id', default=datetime.now(timezone.utc).strftime('m1-%Y%m%dT%H%M%S%fZ'))
    parser.add_argument('--browser-report', type=Path)
    parser.add_argument('--workflow-report', type=Path, action='append', default=[], help='Actual enterprise Topic and research workflow observations; repeat for each report')
    args = parser.parse_args(argv)
    if not args.run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in args.run_id):
        parser.error('run-id must contain only letters, digits, underscore or hyphen')
    out = ROOT / 'outputs/upgrade' / args.run_id
    out.mkdir(parents=True, exist_ok=False)
    checks = []
    artifacts = {}

    def check(name, condition, detail=''):
        checks.append(dict(name=name, passed=bool(condition), detail=detail))

    def load(path, reader=read):
        value = reader(path)
        artifacts[path.relative_to(ROOT).as_posix()] = sha(path)
        return value

    def guarded(name, action):
        try:
            action()
        except (OSError, ValueError, KeyError, TypeError, AssertionError, ET.ParseError) as exc:
            check(name, False, f'{type(exc).__name__}: {exc}')

    schema = contracts()
    (out / 'contracts.json').write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding='utf-8')
    check('typed-contract-export', len(schema) == 9)
    guarded('M1-contract-freeze',lambda:check('M1-schema-drift',load(ROOT/'evals/upgrade/m1/schemas.json')==schema))
    for filename, minimum in [('component-qwen-repair-junit.xml',149), ('boundary-qwen-repair-junit.xml',17), ('query-qwen-repair-retest-junit.xml',35), ('metadata-qwen-repair-junit.xml',1), ('financial-row-glm-repair-junit.xml',5), ('catalog-junit.xml',23), ('research-final-junit.xml',28)]:
        def junit(filename=filename, minimum=minimum):
            root = load(ROOT/'datasets/m1_acceptance'/filename, lambda p: ET.parse(p).getroot())
            cases = list(root.iter('testcase'))
            check(filename, len(cases)>=minimum and all(not any(c.tag in {'failure','error','skipped'} for c in case) for case in cases), f'{len(cases)} executed cases')
        guarded(filename, junit)

    reports = [
        (ROOT/'datasets/m1_acceptance/retrieval-scope.json',4),
        (ROOT/'datasets/m1_acceptance/m1-6b0db39f3c00-live-storage.json',46),
        (ROOT/'datasets/m1_acceptance/m1-research-bae67df38c.json',14),
        (ROOT/'outputs/upgrade/m1-browser-v2/observations.json',14),
        (args.browser_report,21)]
    for i,(path,minimum) in enumerate(reports):
        def observation(path=path, minimum=minimum, i=i):
            if path is None:
                check(f'observation-{i}',False,'Required real execution report not supplied'); return
            data=load(path.resolve()); items=data['checks']
            check(f'observation-{i}',len(items)>=minimum and all(item['passed'] is True for item in items),f'{len(items)} checks')
            if path==args.browser_report:
                names={item['name'] for item in items if item['passed']}
                check('browser-revocation-coverage', {'canonical-version-source-link','citation-current-hover','revoked-loaded-citation-hover-blocked','revoked-history-blocked','revoked-favorite-hidden','revoked-derived-title-hidden'}<=names)
        guarded(f'observation-{i}',observation)

    def workflows():
        names=set()
        for path in args.workflow_report:
            data=load(path.resolve());items=data['checks']
            check('workflow-'+path.name,bool(items) and all(item['passed'] is True for item in items))
            names.update(item['name'] for item in items if item['passed'])
        check('enterprise-workflow-coverage', {'enterprise-topic-summary','topic-other-owner-denied','enterprise-topic-english','research-report-current-sources','research-report-english','research-report-approved'}<=names)
    guarded('enterprise-workflows',workflows)
    def workflow_review():
        data=load(ROOT/'datasets/m1_acceptance/workflow-adjudications.json')
        reviews=data['reviews']
        check('delegated-workflow-source-review',len(reviews)>=2 and all(r['grounded_correct'] is True and r['sha256']==sha(ROOT/r['artifact']) and bool(r['rationale']) for r in reviews))
    guarded('workflow-source-review',workflow_review)

    def restored_runtime():
        manifest=load(ROOT/'outputs/upgrade/m1-qwen37-control-checkout-20261022/manifest.json')
        check('M1-restored-after-control',manifest['status']=='restored' and all(sha(ROOT/r['path'])==r['m1_sha256'] for r in manifest['records']) and all(sha(ROOT/p)==value for p,value in manifest['common_transport'].items()))
        runtime=load(ROOT/'datasets/m1_acceptance/final-runtime-qwen37.json')
        check('live-M1-runtime',runtime['ready_status']==200 and runtime['web_status']==200 and runtime['environment']['KNOWLEDGE_V2_ENABLED']=='true' and runtime['environment']['KNOWLEDGE_CATALOG_REQUIRED']=='true' and all(runtime['environment'][k]=='qwen3.7-max-2026-05-20' for k in ('LLM_MODEL','QUERY_PREPARATION_MODEL','ANSWER_FAST_MODEL','ANSWER_COMPLETENESS_MODEL','RESEARCH_MODEL')))
    guarded('restored-runtime',restored_runtime)

    def candidate():
        snapshot=load(RUN/'runtime_snapshot.json')
        check('benchmark-frozen',sha(BASE/'benchmark_v1.json')==snapshot['benchmark_sha256']==(BASE/'benchmark_v1.sha256').read_text().strip())
        final_run=BASE/'runs/en_m1_performance_qwen37'
        final_snapshot=load(final_run/'runtime_snapshot.json')
        check('business-code-frozen',all(sha(ROOT/p)==value for p,value in final_snapshot['code_sha256'].items()))
        check('model-profile',final_snapshot['environment']['LLM_MODEL']=='qwen3.7-max-2026-05-20' and final_snapshot['performance_concurrency']==1)
        control_run=BASE/'runs/en_m1_control_qwen37_paired'
        profile_paths=sorted(control_run.glob('*-profile.json'))
        assert profile_paths,'Final-model control profile has not been measured'
        control=load(profile_paths[-1])
        guard_keys={'KNOWLEDGE_V2_ENABLED','KNOWLEDGE_CATALOG_REQUIRED','KNOWLEDGE_INDEX_DIR'}
        check('same-model-control-profile',all(final_snapshot['environment'].get(k)==v for k,v in control['environment'].items() if k not in guard_keys))
        check('same-control-hardware',all(final_snapshot.get(k)==control.get(k) for k in ('python','machine','logical_cpu_count')))
        thresholds=load(ROOT/'evals/upgrade/thresholds.json')
        check('frozen-thresholds',thresholds['direct_rag_p95_absolute_ms']==51907.03 and thresholds['fact_citation_max_drop_percentage_points']==2 and thresholds['quality_repair_target']['primary_cases']==59)
        benchmark=load(BASE/'benchmark_v1.json')
        expected={c['id'] for c in benchmark['cases'] if c['split']=='development' and c['id']!='EN-066'}
        for phase in ('quality','performance'):
            phase_run=RUN if phase=='quality' else final_run
            raw=load(phase_run/(phase+'_raw.jsonl'),rows)
            latest={r['request_id']:r for r in raw}
            review=load(phase_run/(phase+'_adjudications.json'))
            check(phase+'-no-current-transport-errors', all(r.get('http_status')==200 and 'error' not in r and r.get('response',{}).get('status')!='llm_error' for r in latest.values()))
            # Retained failures are observations, not a reason to overwrite history.
            chains={}
            for r in raw:chains.setdefault(r['request_id'],[]).append(r)
            valid_chains=True
            for attempts in chains.values():
                for n,r in enumerate(attempts,1):
                    valid_chains=valid_chains and r.get('attempt')==n
                    if n>1:
                        valid_chains=valid_chains and r.get('supersedes_record_sha256')==hashlib.sha256(json.dumps(attempts[n-2],sort_keys=True).encode()).hexdigest()
            check(phase+'-retained-attempt-lineage',valid_chains,f'{len(raw)} attempts; {len(latest)} distinct requests')
            for rid,r in latest.items():
                verdict=review.get(rid,{})
                check(phase+'-review-'+rid,verdict.get('record_sha256')==hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest() and verdict.get('answer_correct') is True and verdict.get('passage_supports_all_requested_facts') is True)
                for cite in r.get('response',{}).get('citations',[]):
                    source=cite.get('source',{}); dep=cite.get('dependency',{})
                    stable=hashlib.sha256((source.get('document_version_id','')+':'+source.get('projection_hash','')+':'+cite.get('chunk_id','')).encode()).hexdigest()
                    check(phase+'-lineage-'+rid+'-'+str(cite.get('citation_id')),cite.get('schema_version')=='knowledge.evidence.v2' and cite.get('evidence_id')==stable and dep.get('sources')==[source] and cite.get('doc_id')==source.get('document_id'))
            if phase=='quality':
                check('quality-complete',len(expected)==59 and set(latest)==expected)
            else:
                ids=['EN-001','EN-013','EN-029','EN-041','EN-044','EN-050','EN-053','EN-056','EN-059','EN-062','EN-063','EN-065']
                check('performance-complete',set(latest)=={f'{cid}-r{n}' for cid in ids for n in (1,2)})
                values=sorted(r['elapsed_ms'] for r in latest.values())
                p95=values[math.ceil(.95*len(values))-1] if values else float('inf')
                check('absolute-performance-cap',p95<=51907.03,f'nearest-rank P95 {p95} ms; cap 51907.03 ms')
                control_rows=load(control_run/'performance_raw.jsonl',rows)
                control_latest={r['request_id']:r for r in control_rows}
                control_values=sorted(r['elapsed_ms'] for r in control_latest.values())
                control_p95=control_values[math.ceil(.95*len(control_values))-1]
                check('same-model-performance-pairs',set(control_latest)==set(latest) and all(control_latest[rid].get('candidate_record_sha256')==hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest() for rid,r in latest.items()))
                control_reviews=load(control_run/'performance_adjudications.json')
                check('same-model-control-semantic-success',all(r.get('http_status')==200 and r.get('response',{}).get('status')=='success' and control_reviews.get(rid,{}).get('record_sha256')==hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest() and control_reviews[rid].get('answer_correct') is True and control_reviews[rid].get('passage_supports_all_requested_facts') is True for rid,r in control_latest.items()))
                check('same-model-performance-ratio',p95<=control_p95*1.15,f'candidate {p95}; control {control_p95} ms')
                check('performance-semantic-success',all(r.get('response',{}).get('status')=='success' for r in latest.values()))
        paired=load(RUN/'paired_quality_report.json')
        check('paired-baseline-final-M0',paired.get('baseline_sha256')==sha(BASE/'runs/en_m0_acceptance_current/summary.json'))
        check('paired-noninferiority',paired.get('bootstrap_iterations',0)>=10000 and paired.get('cluster_unit')=='source_document' and paired['answer_ci_lower_pp']>=-2 and paired['citation_precision_ci_lower_pp']>=-2 and paired.get('input_sha256')=={p:sha(RUN/p) for p in ('quality_raw.jsonl','quality_adjudications.json')})
    guarded('final-candidate-evidence',candidate)
    passed=all(c['passed'] for c in checks)
    result=dict(stage='M1',release_eligible=passed,checks=checks,artifact_sha256=artifacts,
                contracts_sha256=sha(out/'contracts.json'),created_at=datetime.now(timezone.utc).isoformat(),
                review_authority='User-delegated Codex source review; independent human review not claimed')
    (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(report=str(out/'report.json'),release_eligible=passed,passed=sum(c['passed'] for c in checks),failed=sum(not c['passed'] for c in checks))))
    return 0 if passed else 2


if __name__=='__main__':
    raise SystemExit(main())
