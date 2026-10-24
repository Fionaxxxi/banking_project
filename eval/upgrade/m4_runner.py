"""M4 cumulative offline acceptance. Missing, stale or unreviewed evidence blocks release."""
import argparse,json,hashlib,sys
from pathlib import Path
from datetime import datetime,timezone
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[2];DATA=ROOT/'datasets/m4_acceptance'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--stage',choices=['M4'],default='M4');p.add_argument('--run-id',required=True);a=p.parse_args(argv)
    if not a.run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in a.run_id):p.error('Invalid run ID')
    out=ROOT/'outputs/upgrade'/a.run_id;out.mkdir(parents=True,exist_ok=False);checks=[];artifacts={}
    def load(path,fn=read):artifacts[path.relative_to(ROOT).as_posix()]=sha(path);return fn(path)
    def check(name,ok,detail=''):checks.append(dict(name=name,passed=bool(ok),detail=detail))
    def guarded(name,fn):
        try:fn()
        except Exception as exc:check(name,False,type(exc).__name__+': '+str(exc)[:240])
    def contracts():
        sys.path[:0]=[str(ROOT/'agent'),str(ROOT/'data-pipeline')]
        from agent.knowledge.wiki_contracts import WikiBuildRequest,WikiReviewRequest,WikiPublishRequest
        from pipeline.wiki.compiler import Candidate
        check('frozen-contracts',load(ROOT/'evals/upgrade/m4/schemas.json')=={m.__name__:m.model_json_schema() for m in [WikiBuildRequest,WikiReviewRequest,WikiPublishRequest,Candidate]})
        proto=load(ROOT/'evals/upgrade/m4/acceptance_protocol.json')
        check('prespecified-protocol',proto['frozen_before_real_model_measurement'] and proto['model']=='qwen3.7-max' and proto['quality']['exact_claim_support']==1.0 and proto['performance']['reuse_submit_max_ms']==5000)
        baseline=ROOT/'outputs/upgrade/m3-final-20261023-qwen37'
        check('accepted-M3',load(baseline/'report.json')['release_eligible'])
        frozen=load(baseline/'archive_manifest.json')
        check('M3-archive-unchanged',sha(baseline/'source_snapshot.zip')==frozen['source_archive_sha256'])
        prefixes=('agent/agent/query/','agent/agent/runtime/','agent/agent/policy/','agent/agent/formatter/','agent/agent/evidence/','agent/agent/schemas/','agent/agent/llm/','toolset/','data-pipeline/parsing/','data-pipeline/parsers/','data-persistence/storage/')
        critical={k:v for k,v in frozen['source_sha256'].items() if k.startswith(prefixes)}
        selection=load(ROOT/'evals/upgrade/m4/normal_rag_baseline.json')
        check('normal-RAG-code-retained',selection['source_archive_sha256']==frozen['source_archive_sha256'] and critical==selection['files'] and len(critical)==selection['expected_count']==100 and all(sha(ROOT/k)==v for k,v in critical.items()),str(len(critical))+' frozen source files')
    guarded('contracts-and-baseline',contracts)
    def unit():
        cases=list(load(DATA/'final-unit-v2.xml',lambda p:ET.parse(p).getroot()).iter('testcase'))
        check('unit-selection',len(cases)==37)
        for case in cases:check('unit-'+case.get('name'),all(c.tag not in {'failure','error','skipped'} for c in case))
        extra=list(load(DATA/'legacy-snapshot-unit.xml',lambda p:ET.parse(p).getroot()).iter('testcase'))
        check('legacy-read-snapshot-fence',len(extra)==1 and all(not list(c) for c in extra))
        check('startup-parse',load(DATA/'startup-check.json')['passed'])
    guarded('unit-and-startup',unit)
    def workflows():
        for file,minimum in [('real-builds.json',15),('publication.json',20),('final-workflows.json',29),('projection.json',20),('faults-v2.json',9),('automatic-event.json',3),('cleanup.json',7),('cleanup-fence.json',5),('original-adapter.json',2)]:
            report=load(DATA/file);items=report['checks'];check(file+'-coverage',len(items)>=minimum and not report.get('cleanup_errors'))
            for c in items:check(file+':'+c['name'],c['passed'] is True)
        event=load(DATA/'automatic-event.json')
        check('real-deployed-automatic-reuse',event['draft']['result']['reused_candidates']>0 and len(event['draft']['result']['reused_page_hashes'])>=6 and event['draft']['status']=='reviewing')
        public=load(DATA/'public-source.json')['draft']['result'];usage=public['usage']
        check('real-industry-source-backend',usage['provider_calls']==1 and usage['usage_status']=='reported' and 0<usage['completion_tokens']<=4000 and not public['skipped'])
    guarded('real-workflows',workflows)
    def quality():
        from pipeline.wiki.compiler import Candidate,compile_pages
        reviews=load(DATA/'semantic_reviews.json');audit=load(DATA/'claim-audit.json')
        initial=load(DATA/'real-builds.json');pub=load(DATA/'publication.json')
        drafts={scope:e['draft'] for scope,e in initial['scopes'].items()}
        drafts.update({scope+'-incremental':e['incremental_draft'] for scope,e in pub['scopes'].items()})
        drafts['public-original']=load(DATA/'public-source.json')['draft'];drafts['automatic-final']=load(DATA/'automatic-event.json')['draft']
        check('quality-cohort',len(reviews)==len(drafts)==len(audit['records'])==6 and set(reviews)==set(drafts))
        for label,draft in drafts.items():
            v=reviews[label]
            check('review-'+label,v['passed'] and v['build_id']==draft['build_id'] and v['draft_sha256']==hashlib.sha256(json.dumps(draft,sort_keys=True).encode()).hexdigest() and len(v['rationale'])>40 and v['review_authority']=='User-delegated Codex semantic/source review')
        total=0
        for record in audit['records']:
            result=record['result'];evidence=record['evidence'];config=record['config']
            proposed=[{k:c[k] for k in Candidate.model_fields} for c in result['candidates']]
            check('recompile-'+record['label'],compile_pages(proposed,evidence,config)['pages']==result['pages'])
            check('page-types-'+record['label'],{p['page_type'] for p in result['pages']}=={'concept','entity','topic_index'})
            for page in result['pages']:
                check('scope-'+record['label']+page['page_id'],bool(page['source_dependencies']) and all(s['source_scope']==config['scope'] for s in page['source_dependencies']) and page['citation_authority'] is False)
                for claim in page['claims']:
                    total+=1
                    check('claim-'+record['label']+claim['claim_id'],all(evidence[r['evidence_id']]['text'][r['start']:r['end']]==claim['text'] and evidence[r['evidence_id']]['source'] in claim['dependencies'] and evidence[r['evidence_id']]['source'] in page['source_dependencies'] for r in claim['evidence_refs']))
        check('exact-historical-extracts',total==52 and audit['passed'] and audit['exact_support']==audit['dependency_completeness']==1.0,'Repeated development revisions; no independent sample or holdout accuracy claim')
    guarded('delegated-quality-and-exact-replay',quality)
    def performance():
        data=load(DATA/'performance.json');check('no-provider-performance',data['passed'] and data['provider_calls']==0 and data['limits_ms']==5000)
        for scope in ('enterprise','personal'):
            rows=data['samples'][scope];check(scope+'-performance-samples',len(rows)==10)
            for i,r in enumerate(rows):check(scope+'-timing-'+str(i),0<r['search_ms']<=5000 and 0<r['reuse_ms']<=5000)
    guarded('offline-performance',performance)
    def runtime():
        data=load(DATA/'final-runtime.json');env=data['environment']
        check('M4-final-live',data['ready_status']==data['web_status']==200 and data['original_documents_preserved']==29 and env['KNOWLEDGE_WIKI_BUILD_ENABLED']=='true' and env['LLM_MODEL']=='qwen3.7-max')
        check('frozen-current-runtime',all(sha(ROOT/p)==h for p,h in data['code_sha256'].items()))
    guarded('runtime',runtime)
    passed=bool(checks) and all(c['passed'] for c in checks)
    report=dict(stage='M4',release_eligible=passed,created_at=datetime.now(timezone.utc).isoformat(),checks=checks,artifact_sha256=artifacts,review_authority='User-delegated Codex review; cumulative controlled offline development acceptance, no independent human/holdout claim')
    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(dict(report=str(out/'report.json'),release_eligible=passed,passed=sum(c['passed'] for c in checks),failed=sum(not c['passed'] for c in checks))))
    return 0 if passed else 2
if __name__=='__main__':raise SystemExit(main())
