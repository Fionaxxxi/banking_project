"""M2 evidence gate. Missing, stale, failed or unreviewed evidence blocks release."""
import argparse,hashlib,json,math,sys
from datetime import datetime,timezone
from pathlib import Path
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'datasets/finance_en_v1/evaluation'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def rows(p):return [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()]
def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--stage',choices=['M2'],default='M2');parser.add_argument('--run-id',default=datetime.now(timezone.utc).strftime('m2-%Y%m%dT%H%M%S'));parser.add_argument('--live-report',type=Path,action='append',default=[]);args=parser.parse_args(argv)
    if not args.run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in args.run_id):parser.error('Invalid run ID')
    out=ROOT/'outputs/upgrade'/args.run_id;out.mkdir(parents=True,exist_ok=False);checks=[];artifacts={}
    def check(name,condition,detail=''):checks.append(dict(name=name,passed=bool(condition),detail=detail))
    def load(p,reader=read):
        p=p.resolve();assert ROOT.resolve() in p.parents
        data=reader(p);artifacts[p.relative_to(ROOT).as_posix()]=sha(p);return data
    def guarded(name,fn):
        try:fn()
        except Exception as exc:check(name,False,type(exc).__name__+': '+str(exc)[:300])
    def schema():
        sys.path.insert(0,str(ROOT/'data-pipeline'))
        from parsing.contracts import ParseRequest,ParseResult,PageIR,Region,ParsedBlock,CellV2,TableArtifact
        current={m.__name__:m.model_json_schema() for m in (ParseRequest,ParseResult,PageIR,Region,ParsedBlock,CellV2,TableArtifact)}
        check('parser-contract-freeze',current==load(ROOT/'evals/upgrade/m2/schemas.json'))
    guarded('contracts',schema)
    def unit():
        for path,minimum in [('datasets/m2_acceptance/regression-m.xml',49),('outputs/upgrade/m2-development/real-q.xml',12),('outputs/upgrade/m2-development/tables-u.xml',2),('outputs/upgrade/m2-development/images-v.xml',2),('datasets/m2_acceptance/legacy-p.xml',46),('datasets/m2_acceptance/catalog-r.xml',23),('datasets/m2_acceptance/date-s.xml',40),('datasets/m2_acceptance/entity-t.xml',41)]:
            root=load(ROOT/path,lambda p:ET.parse(p).getroot());cases=list(root.iter('testcase'))
            check(path,len(cases)>=minimum and all(not any(c.tag in {'failure','error','skipped'} for c in case) for case in cases),str(len(cases))+' cases')
    guarded('unit-regressions',unit)
    def observations():
        names=set()
        for path,minimum in [(ROOT/'outputs/upgrade/m2-browser/observations.json',11),(ROOT/'outputs/upgrade/m2-browser-review-route-v2/observations.json',13),(ROOT/'outputs/upgrade/m2-browser-locations/observations.json',8),(ROOT/'outputs/upgrade/m2-development/gold-final-20261023/report.json',4),*[(p,1) for p in args.live_report]]:
            data=load(path);items=data['checks'];check(path.name+'-'+str(len(checks)),len(items)>=minimum and all(c['passed'] is True for c in items) and not data.get('cleanup_errors'),str(len(items))+' checks');names.update(c['name'] for c in items if c['passed'])
        required={'enterprise-personal-same-structure','reviewed-version-is-active','parse-artifact-physically-cleaned','ttl-parse-artifact-physically-removed','same-request-recovers','stale-worker-fenced','docx-real-retrieval','xlsx-real-retrieval','md-real-retrieval','png-real-retrieval','viewer-server-chunk-highlight','loaded-viewer-revoked','ui-review-queued'}
        check('real-workflow-coverage',required<=names,str(sorted(required-names)))
    guarded('real-observations',observations)
    def quality():
        run=BASE/'runs/en_m2_candidate_qwen37';raw=load(run/'quality_raw.jsonl',rows);latest={r['request_id']:r for r in raw};reviews=load(run/'quality_adjudications.json')
        benchmark=load(BASE/'benchmark_v1.json');expected={c['id'] for c in benchmark['cases'] if c['split']=='development' and c['id']!='EN-066'}
        check('quality-selection',set(latest)==set(reviews)==expected and len(expected)==59)
        for rid,r in latest.items():
            v=reviews.get(rid,{})
            check('quality-'+rid,r.get('http_status')==200 and r.get('response',{}).get('status') in {'success','no_relevant_context'} and v.get('record_sha256')==hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest() and v.get('answer_correct') is True and v.get('passage_supports_all_requested_facts') is True and bool(v.get('rationale')))
        paired=load(run/'paired_quality_report.json')
        check('quality-final-M1-baseline',paired['baseline_sha256']==sha(BASE/'runs/en_m1_candidate_v3/quality_adjudications.json'))
        check('quality-noninferiority',paired['bootstrap_iterations']>=10000 and paired['cluster_unit']=='source_document' and paired['answer_ci_lower_pp']>=-2 and paired['citation_precision_ci_lower_pp']>=-2 and paired['input_sha256']=={p:sha(run/p) for p in ('quality_raw.jsonl','quality_adjudications.json')})
    guarded('quality',quality)
    def performance():
        candidate=BASE/'runs/en_m2_performance_qwenmax';control=BASE/'runs/en_m2_control_qwenmax_m1';snap=load(candidate/'runtime_snapshot.json');protocol=load(ROOT/'evals/upgrade/m2/qwenmax_performance_protocol.json')
        check('performance-prespecified-thresholds',protocol['frozen_before_measurement'] is True and protocol['relative_p95_max']==1.15 and protocol['global_p95_ms_max']==51907.03 and protocol['requests']==24)
        final_profile=load(sorted((candidate/'resume_profiles').glob('*.json'))[-1])
        check('performance-model-and-source',snap['environment']['LLM_MODEL']=='qwen-max' and snap['performance_concurrency']==1 and all(sha(ROOT/p)==h for p,h in final_profile['code_sha256'].items()))
        check('performance-repair-disclosed',all(p in {'agent/agent/runtime/runner.py','eval/upgrade/run_m2_candidate.py'} for p in final_profile.get('disclosed_source_changes',{})))
        data=[]
        for folder in (candidate,control):
            raw=load(folder/'performance_raw.jsonl',rows);latest={r['request_id']:r for r in raw};reviews=load(folder/'performance_adjudications.json');data.append(latest)
            check(folder.name+'-complete',len(latest)==24 and set(reviews)==set(latest))
            for rid,r in latest.items():
                v=reviews.get(rid,{})
                indices=v.get('supporting_citation_indices',[])
                check(folder.name+'-'+rid,r.get('response',{}).get('status')=='success' and r.get('model')=='qwen-max' and v.get('record_sha256')==hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest() and v.get('answer_correct') is True and v.get('passage_supports_all_requested_facts') is True and bool(v.get('rationale')) and bool(indices) and len(indices)==len(set(indices)) and all(1<=i<=len(r['response'].get('citations',[])) for i in indices))
        a,b=data
        check('performance-matched-pairs',set(a)==set(b) and all(b[rid]['candidate_record_sha256']==hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest() for rid,r in a.items()))
        p95=lambda data:sorted(r['elapsed_ms'] for r in data.values())[math.ceil(.95*len(data))-1]
        check('performance-absolute',p95(a)<=protocol['global_p95_ms_max'],str(p95(a)))
        check('performance-relative',p95(a)<=p95(b)*protocol['relative_p95_max'],f'M2 {p95(a)} / M1 {p95(b)} ms')
        control_profile=load(sorted(control.glob('*-profile.json'))[-1]);guard={'KNOWLEDGE_PARSE_V2_ENABLED'}
        compatibility=load(ROOT/'evals/upgrade/m2/qwenmax_control_compatibility_protocol.json')
        manifest=load(ROOT/'datasets/m2_acceptance/m1-control-manifest.json');original=load(ROOT/'datasets/m2_acceptance/m1-control-manifest-original.json')
        correction=compatibility['common_correction']
        check('control-common-correction-disclosed',compatibility['frozen_before_control_retries'] is True and manifest['common_correction']==compatibility and compatibility['accepted_M1_archive_sha256']==sha(ROOT/'outputs/upgrade/m1-final-20261022-qwen37/source_snapshot.zip') and original['files'][correction]==compatibility['original_sha256'] and manifest['files'][correction]==compatibility['corrected_sha256'] and {p for p,h in manifest['files'].items() if original['files'].get(p)!=h}=={correction})
        check('control-source-frozen',all(sha(ROOT/'.tmp/m2-m1-control'/p)==h for p,h in manifest['files'].items()))
        def constraints(path):return path.read_text(encoding='utf-8').split('    def _apply_execution_constraints(',1)[1].split('    def _execute_tool(',1)[0]
        check('same-common-query-constraint',constraints(ROOT/correction)==constraints(ROOT/'.tmp/m2-m1-control'/correction))
        check('performance-same-profile',all(snap['environment'].get(k)==v for k,v in control_profile['environment'].items() if k not in guard))
        check('performance-same-hardware',all(snap[k]==control_profile[k] for k in ('python','machine','logical_cpu_count')))
    guarded('performance',performance)
    def runtime():
        data=load(ROOT/'datasets/m2_acceptance/final-runtime.json')
        check('M2-restored-live',data['ready_status']==200 and data['web_status']==200 and data['environment']['KNOWLEDGE_PARSE_V2_ENABLED']=='true' and data['environment']['LLM_MODEL']=='qwen-max' and data['original_documents_preserved']==29)
        check('live-source-freeze',all(sha(ROOT/p)==h for p,h in data['code_sha256'].items()))
        check('accepted-M1-archive',load(ROOT/'outputs/upgrade/m1-final-20261022-qwen37/report.json')['release_eligible'] is True)
    guarded('runtime',runtime)
    passed=all(c['passed'] for c in checks);result=dict(stage='M2',release_eligible=passed,created_at=datetime.now(timezone.utc).isoformat(),checks=checks,artifact_sha256=artifacts,review_authority='User-delegated Codex source review; independent human review not claimed')
    (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(dict(report=str(out/'report.json'),release_eligible=passed,passed=sum(c['passed'] for c in checks),failed=sum(not c['passed'] for c in checks))))
    return 0 if passed else 2
if __name__=='__main__':raise SystemExit(main())
