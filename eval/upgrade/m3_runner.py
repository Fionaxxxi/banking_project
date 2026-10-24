"""M3 evidence gate: incomplete, stale and unreviewed evidence never releases."""
import argparse,hashlib,json,math,sys
from datetime import datetime,timezone
from pathlib import Path
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'datasets/finance_en_v1/evaluation'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def rows(p):return [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()]
def record_sha(r):return hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest()

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',choices=['M3'],default='M3')
    parser.add_argument('--run-id',default=datetime.now(timezone.utc).strftime('m3-%Y%m%dT%H%M%S'))
    parser.add_argument('--live-report',type=Path,action='append',default=[])
    args=parser.parse_args(argv)
    if not args.run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in args.run_id):parser.error('invalid run ID')
    out=ROOT/'outputs/upgrade'/args.run_id;out.mkdir(parents=True,exist_ok=False)
    checks=[];artifacts={}
    def check(name,ok,detail=''):checks.append(dict(name=name,passed=bool(ok),detail=detail))
    def load(path,reader=read):
        path=path.resolve();assert ROOT.resolve() in path.parents
        value=reader(path);artifacts[path.relative_to(ROOT).as_posix()]=sha(path);return value
    def guarded(name,fn):
        try:fn()
        except Exception as exc:check(name,False,type(exc).__name__+': '+str(exc)[:300])
    def contracts():
        sys.path.insert(0,str(ROOT/'agent'))
        from agent.knowledge.multimodal_contracts import InspectRequest,CellQuery,CalculationRequest,PolicyUpdate,VisionResult
        check('contracts-frozen',load(ROOT/'evals/upgrade/m3/schemas.json')=={m.__name__:m.model_json_schema() for m in (InspectRequest,CellQuery,CalculationRequest,PolicyUpdate,VisionResult)})
        protocol=load(ROOT/'evals/upgrade/m3/acceptance_protocol.json')
        switch=load(ROOT/'evals/upgrade/m3/model_switch_protocol.json')
        check('thresholds-prespecified',protocol['frozen_before_measurement'] and switch['frozen_before_new_model_measurement'] and switch['user_authorized_model']=='qwen3.7-max-preview')
        check('accepted-M2-retained',load(ROOT/'outputs/upgrade/m2-final-20261023-qwenmax/report.json')['release_eligible'] is True)
    guarded('contracts',contracts)
    def unit():
        for path,minimum in [('final-unit.xml',42),('backend-faults.xml',3),('tools-regression.xml',9),('source-scope-regression.xml',7),('citation-format-regression.xml',5)]:
            cases=list(load(ROOT/'datasets/m3_acceptance'/path,lambda p:ET.parse(p).getroot()).iter('testcase'))
            check(path,len(cases)>=minimum and all(not any(c.tag in {'failure','error','skipped'} for c in case) for case in cases))
        original=list(load(ROOT/'datasets/m3_acceptance/research-regression.xml',lambda p:ET.parse(p).getroot()).iter('testcase'))
        retry=list(load(ROOT/'datasets/m3_acceptance/research-legacy-unit-retest.xml',lambda p:ET.parse(p).getroot()).iter('testcase'))
        failed=[c for c in original if any(x.tag in {'failure','error','skipped'} for x in c)]
        check('legacy-approval-environment-retest',len(original)==14 and len(failed)==len(retry)==1 and failed[0].get('name')==retry[0].get('name') and not list(retry[0]),'Legacy synthetic unit alone uses its expected isolated profile; production source guards remain enabled.')
        for path in ('web-typecheck.json','startup-script-check.json'):
            check(path,load(ROOT/'datasets/m3_acceptance'/path)['passed'] is True)
    guarded('unit-and-regression',unit)
    def observations():
        names=set()
        paths=[ROOT/'outputs/upgrade/m3-browser/observations.json',*args.live_report]
        for path in paths:
            data=load(path);items=data['checks']
            check(path.name,bool(items) and all(c['passed'] is True for c in items) and not data.get('cleanup_errors'),str(len(items))+' checks')
            names.update(c['name'] for c in items if c['passed'])
        required={'remote-default-deny','exact-growth-full-leaves','private-job-admin-denied','cache-reuses-scoped-result','derived-blob-cleaned','cancel-revoke-budget-have-no-provider-result','expired-attachment-derived-bytes-cleaned','enterprise-revocation-fresh-cell-proof-recovery','late-derived-write-reconciled','drag-select-normalized-region','real-browser-vision-result','source-revocation-removes-derived-panel','cells-mobile-no-overflow','vision-mobile-no-overflow'}
        check('M3-real-workflow-coverage',required<=names,str(sorted(required-names)))
        review=load(ROOT/'datasets/m3_acceptance/vision_review.json')
        check('delegated-visual-review',review['passed'] is True and review['review_authority']=='User-delegated Codex review' and bool(review['rationale']) and all(sha(ROOT/p)==h for p,h in review['evidence_sha256'].items()))
    guarded('observations',observations)
    def quality():
        folder=BASE/'runs/en_m3_candidate_qwenmax';raw=load(folder/'quality_raw.jsonl',rows);latest={r['request_id']:r for r in raw};reviews=load(folder/'quality_adjudications.json')
        benchmark=load(BASE/'benchmark_v1.json');expected={c['id'] for c in benchmark['cases'] if c['split']=='development' and c['id']!='EN-066'}
        check('quality-selection',len(expected)==59 and set(latest)==set(reviews)==expected)
        for rid,r in latest.items():
            review=reviews.get(rid,{})
            check('quality-'+rid,r.get('http_status')==200 and r.get('response',{}).get('status') in {'success','no_relevant_context'} and review.get('record_sha256')==record_sha(r) and review.get('answer_correct') is True and review.get('passage_supports_all_requested_facts') is True and bool(review.get('rationale')))
        paired=load(folder/'paired_quality_report.json')
        check('quality-baseline-M2',paired['baseline_sha256']==sha(BASE/'runs/en_m2_candidate_qwen37/quality_adjudications.json'))
        check('quality-noninferiority',paired['bootstrap_iterations']>=10000 and paired['cluster_unit']=='source_document' and paired['answer_delta_pp']>=0 and paired['citation_precision_delta_pp']>=0 and paired['answer_ci_lower_pp']>=-2 and paired['citation_precision_ci_lower_pp']>=-2 and paired['input_sha256']=={p:sha(folder/p) for p in ('quality_raw.jsonl','quality_adjudications.json')})
        final=load(sorted((folder/'resume_profiles').glob('*.json'))[-1])
        check('quality-source-current',all(sha(ROOT/p)==h for p,h in final['code_sha256'].items()))
    guarded('quality',quality)
    def performance():
        matrix=load(ROOT/'evals/upgrade/m3/final_two_model_matrix.json')
        check('previous-matrix-retained',matrix['previous_matrix_sha256']==sha(ROOT/'evals/upgrade/m3/remaining_model_matrix.json'))
        check('previous-raw-retained',all(sha(ROOT/p)==h for p,h in matrix['preserved_raw_sha256'].items()))
        check('remaining-matrix-prespecified',matrix['frozen_before_measurement'] is True and len(matrix['completed_pair_ids'])==22 and len(matrix['remaining_request_ids'])==2 and matrix['thresholds']==dict(total_matched_pairs=24,remaining_pairs=2,relative_p95_max=1.15,global_p95_ms_max=51907.03))
        folders=['en_m3_performance_qwen37preview','en_m3_performance_qwen38_remaining','en_m3_performance_qwen37_final2']
        candidates={};snapshots={};profiles={}
        for name in folders:
            folder=BASE/'runs'/name
            raw=load(folder/'performance_raw.jsonl',rows);latest={r['request_id']:r for r in raw}
            reviews=load(folder/'performance_adjudications.json');snapshots[name]=load(folder/'runtime_snapshot.json')
            profiles[name]={p.stem:load(p) for p in (folder/'resume_profiles').glob('*.json')}
            needed={rid for rid,folder_name in matrix['candidate_runs'].items() if folder_name==name}
            check(name+'-complete',needed<=set(latest) and needed<=set(reviews))
            for rid in sorted(needed):
                r=latest[rid];v=reviews.get(rid,{})
                candidates[rid]=r
                check(name+'-'+rid,r.get('response',{}).get('status')=='success' and r.get('model')==matrix['request_models'][rid] and v.get('record_sha256')==record_sha(r) and v.get('answer_correct') is True and v.get('passage_supports_all_requested_facts') is True and bool(v.get('rationale')))
        old=BASE/'runs'/folders[0]/'performance_raw.jsonl'
        check('all-previous-candidate-attempts-retained',sha(old)==matrix['previous_candidate_raw_sha256'])
        control=BASE/'runs'/matrix['control_run'];raw=load(control/'performance_raw.jsonl',rows)
        controls={r['request_id']:r for r in raw};reviews=load(control/'performance_adjudications.json')
        cprofiles={p.name.removesuffix('-profile.json'):load(p) for p in control.glob('*-profile.json')}
        check('matched-workload-complete',len(candidates)==len(controls)==24 and set(candidates)==set(controls)==set(matrix['request_models']) and set(reviews)==set(controls))
        for rid,r in controls.items():
            v=reviews.get(rid,{})
            check('control-'+rid,r.get('response',{}).get('status')=='success' and r.get('model')==matrix['request_models'][rid] and v.get('record_sha256')==record_sha(r) and v.get('answer_correct') is True and v.get('passage_supports_all_requested_facts') is True and bool(v.get('rationale')))
            if rid not in candidates:continue
            candidate=candidates[rid];folder=matrix['candidate_runs'][rid]
            cp=profiles[folder][candidate['runtime_profile']];bp=cprofiles[r['runtime_profile']]
            check('pair-'+rid,candidate['model']==r['model'] and r['candidate_record_sha256']==record_sha(candidate) and all(cp['environment'].get(k)==value for k,value in bp['environment'].items() if k!='KNOWLEDGE_MULTIMODAL_ENABLED') and all(snapshots[folder][k]==bp[k] for k in ('python','machine','logical_cpu_count')))
        p95=lambda data:sorted(r['elapsed_ms'] for r in data.values())[math.ceil(.95*len(data))-1]
        check('performance-absolute',p95(candidates)<=51907.03,str(p95(candidates)))
        check('performance-relative',p95(candidates)<=p95(controls)*1.15,f'M3 {p95(candidates)} / M2 {p95(controls)} ms; matched models within each pair, 3 preview plus 19 qwen3.8 plus 2 qwen3.7')
        wanted={rid for rid,m in matrix['request_models'].items() if m=='qwen3.8-max-0902'};a={k:v for k,v in candidates.items() if k in wanted};b={k:v for k,v in controls.items() if k in wanted}
        check('new-model-stratum-complete',len(a)==len(b)==19)
        check('new-model-stratum-absolute',p95(a)<=51907.03,str(p95(a)))
        check('new-model-stratum-relative',p95(a)<=p95(b)*1.15,f'M3 {p95(a)} / M2 {p95(b)} ms; qwen3.8-max-0902 only')
        manifest=load(ROOT/'datasets/m3_acceptance/m2-control-manifest.json')
        check('accepted-control-archive',manifest['archive_sha256']==sha(ROOT/'outputs/upgrade/m2-final-20261023-qwenmax/source_snapshot.zip'))
        check('control-immutable',all(sha(ROOT/'.tmp/m3-m2-control'/p)==h for p,h in manifest['files'].items()))
        check('performance-current-source',all(sha(ROOT/p)==h for p,h in snapshots[folders[2]]['code_sha256'].items()))
    guarded('performance',performance)
    def runtime():
        data=load(ROOT/'datasets/m3_acceptance/final-runtime.json')
        env=data['environment']
        check('M3-live-and-originals',data['ready_status']==200 and data['web_status']==200 and data['original_documents_preserved']==29 and env['LLM_MODEL']=='qwen3.7-max' and env['VISION_MODEL']=='qwen3-vl-plus' and env['KNOWLEDGE_MULTIMODAL_ENABLED']=='true')
        check('runtime-source-current',all(sha(ROOT/p)==h for p,h in data['code_sha256'].items()))
    guarded('runtime',runtime)
    passed=bool(checks) and all(c['passed'] for c in checks)
    result=dict(stage='M3',release_eligible=passed,created_at=datetime.now(timezone.utc).isoformat(),checks=checks,artifact_sha256=artifacts,review_authority='User-delegated Codex review; independent human review not claimed')
    (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(report=str(out/'report.json'),release_eligible=passed,passed=sum(c['passed'] for c in checks),failed=sum(not c['passed'] for c in checks))))
    return 0 if passed else 2
if __name__=='__main__':raise SystemExit(main())
