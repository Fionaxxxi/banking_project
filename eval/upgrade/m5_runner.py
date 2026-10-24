"""Cumulative controlled M5 development acceptance; no holdout/production SLA claim."""
import argparse,hashlib,json,sys
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[2];DATA=ROOT/'datasets/m5_acceptance'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--stage',choices=['M5'],default='M5');p.add_argument('--run-id',required=True);a=p.parse_args(argv)
    if not a.run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in a.run_id):p.error('Invalid run ID')
    out=ROOT/'outputs/upgrade'/a.run_id;out.mkdir(parents=True,exist_ok=False);checks=[];artifacts={}
    def read(path):
        artifacts[path.relative_to(ROOT).as_posix()]=sha(path)
        return json.loads(path.read_text(encoding='utf-8'))
    def check(n,ok,detail=''):checks.append(dict(name=n,passed=bool(ok),detail=detail))
    def guarded(n,fn):
        try:fn()
        except Exception as e:check(n,False,type(e).__name__+': '+str(e)[:200])
    def baseline():
        check('M4-predecessor-accepted',read(ROOT/'outputs/upgrade/m4-final-20261023-qwen37/report.json')['release_eligible'])
        archive=read(ROOT/'outputs/upgrade/m4-final-20261023-qwen37/archive_manifest.json')
        check('M4-archive-unchanged',sha(ROOT/'outputs/upgrade/m4-final-20261023-qwen37/source_snapshot.zip')==archive['source_archive_sha256']=='b3251de4b001482256030ba5147b5c31bf2b740fe55c6e40aebcc3872f1e0465')
        proto=read(ROOT/'evals/upgrade/m5/acceptance_protocol.json');check('M5-scope-protocol',proto['stage']=='M5' and len(proto['gates'])==9)
        check('final-contracts-frozen',read(ROOT/'evals/upgrade/m5/schemas.json')==read(DATA/'final-schemas.json'))
        check('startup-script-parses',read(DATA/'startup-check.json')['passed'])
        check('M4-wiki-compiler-retained',sha(ROOT/'data-pipeline/pipeline/wiki/compiler.py')==archive['source_sha256']['data-pipeline/pipeline/wiki/compiler.py'])
    guarded('baseline',baseline)
    def unit():
        path=DATA/'unit-final-frozen.xml';artifacts[path.relative_to(ROOT).as_posix()]=sha(path)
        cases=list(ET.parse(path).getroot().iter('testcase'));check('unit-selection',len(cases)==51)
        for c in cases:check('unit:'+c.get('name'),all(x.tag not in {'failure','error','skipped'} for x in c))
    guarded('unit',unit)
    def workflow():
        for file,minimum in [('live.json',30),('budgets.json',9),('navigation.json',14),('memory_sources.json',8),('visual.json',7),('structured.json',7),('invalidation.json',18),('cleanup.json',8),('input_budget.json',3)]:
            data=read(DATA/file);latest={c['name']:c for c in data['checks']};check(file+'-coverage',len(latest)>=minimum)
            for n,c in latest.items():check(file+':'+n,c['passed'] is True)
        research=read(DATA/'research.json');latest={c['name']:c for c in research['checks']}
        resolutions={'real-worker-evidence-review':'retry-real-worker-evidence-review'}
        check('research-coverage',len(latest)>=30)
        for n,c in latest.items():check('research:'+n,c['passed'] is True or n in resolutions and latest[resolutions[n]]['passed'] is True,'Retained failed attempt resolved by '+resolutions[n] if not c['passed'] and n in resolutions else '')
        for name,job,reviewfile in [('private',research['completed'],'research_semantic_review.json'),('mixed',research['mixed']['completed'],'mixed_semantic_review.json')]:
            review=read(DATA/reviewfile)
            check(name+'-review-bound-to-final-report',job['status']=='completed' and review['passed'] and review['report_version']==job['report_version'] and review['report_sha256']==hashlib.sha256(job['report'].encode()).hexdigest() and review['review_authority']=='User-delegated Codex semantic/source review')
            check(name+'-all-claims-explicitly-reviewed',bool(job['claim_verification']) and all(c['structural_status']=='passed' and c['semantic_status']=='reviewed_by_approver' for c in job['claim_verification']))
        check('mixed-expansion-approval-frozen',len(research['mixed']['paused']['request']['knowledge_sources'])==1 and len(research['mixed']['completed']['request']['knowledge_sources'])==2)
    guarded('live-workflows',workflow)
    def browser():
        data=read(DATA/'browser/state.json');latest={c['name']:c for c in data['checks']}
        check('browser-completed-and-cleaned',data['finish_passed'] and data['cleanup_passed'] and not data.get('error'))
        check('browser-coverage',len(latest)>=20)
        for n,c in latest.items():check('browser:'+n,c['passed'] is True)
        for image in ('wiki-desktop.png','wiki-mobile.png','memory-desktop.png','memory-mobile.png'):
            path=DATA/'browser'/image;artifacts[path.relative_to(ROOT).as_posix()]=sha(path);check('browser-capture:'+image,path.stat().st_size>1000)
        review=read(DATA/'browser/semantic_review.json')
        check('browser-wiki-reviewed',review['passed'] and review['draft_sha256']==hashlib.sha256(json.dumps(data['draft'],sort_keys=True).encode()).hexdigest())
        final=read(DATA/'browser/final-smoke.json');check('final-browser-confirmed',final['passed'] and len(final['checks'])==6)
        for c in final['checks']:check('final-browser:'+c['name'],c['passed'] is True)
    guarded('browser',browser)
    def quality():
        data=read(DATA/'questions.json');reviews=read(DATA/'question_reviews.json')
        check('three-source-modes',set(data['cases'])=={'personal','enterprise','mixed'})
        for n,c in data['cases'].items():
            r=reviews[n];check('question:'+n,c['http_status']==200 and c['response']['status']=='success' and bool(c['response']['citations']) and r['passed'] and r['response_sha256']==hashlib.sha256(json.dumps(c['response'],sort_keys=True).encode()).hexdigest())
        drafts=read(DATA/'live.json')['scopes'];reviews=read(DATA/'semantic_reviews.json')
        for n,e in drafts.items():check('wiki-review:'+n,reviews[n]['passed'] and reviews[n]['draft_sha256']==hashlib.sha256(json.dumps(e['draft'],sort_keys=True).encode()).hexdigest())
        timings=read(DATA/'navigation.json')['samples_ms']
        for n,values in timings.items():check('navigation-performance:'+n,len(values)==10 and all(0<x<5000 for x in values))
        visual=read(DATA/'visual.json');payload=visual['observation']['observation']
        check('real-visual-derived-only',payload['model_id']=='qwen3-vl-plus' and payload['citation_authority'] is False and payload['extracted_values']==[] and payload['usage']['completion_tokens']>0)
    guarded('quality-and-bounded-performance',quality)
    def runtime():
        d=read(DATA/'final-runtime.json');env=d['environment']
        check('final-live',d['ready_status']==d['web_status']==200)
        check('original-29-bytes-retained',d['original_documents_preserved']==d['active_documents']==29 and len(d['originals'])==29)
        check('final-model-and-flags',env['LLM_MODEL']==env['RESEARCH_MODEL']=='qwen3.7-max' and env['VISION_MODEL']=='qwen3-vl-plus' and all(env[k]=='true' for k in env if k.startswith('KNOWLEDGE_')))
        check('source-fingerprints-final',all(sha(ROOT/p)==h for p,h in d['code_sha256'].items()))
        web=read(DATA/'final-web-runtime.json');check('deployed-web-source-fingerprints-final',all(sha(ROOT/p)==h for p,h in web['code_sha256'].items()) and 'web/src/pages/wiki.vue' in web['code_sha256'] and 'web/src/pages/memory.vue' in web['code_sha256'])
        check('wiki-and-multimodal-tools-present',{'wiki_search','wiki_read_page','wiki_read_sources','wiki_search_evidence','query_table_cells','calculate_from_evidence','inspect_document_region'}<=set(d['tools']))
        worker=read(DATA/'research-worker-runtime.json');check('research-worker-same-object-store-and-tools',worker['object_backend']=='minio' and worker['multimodal']=='true' and worker['required_tools_present'])
        image=read(DATA/'image-runtime.json');check('final-web-image-recorded',image['tag']=='bank-agent-m5-web:current' and image['web_image_id'].startswith('sha256:'))
    guarded('runtime',runtime)
    passed=bool(checks) and all(c['passed'] for c in checks)
    report=dict(stage='M5',release_eligible=passed,created_at=datetime.now(timezone.utc).isoformat(),checks=checks,artifact_sha256=artifacts,
        scope='Cumulative controlled development acceptance. Three same-fixture QA modes, two reviewed research reports, 20 warm navigation samples and one visual observation; no independent holdout accuracy, whole-corpus Wiki rollout or production SLA claim.',review_authority='User-delegated Codex semantic/source review')
    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({'report':str(out/'report.json'),'release_eligible':passed,'passed':sum(c['passed'] for c in checks),'failed':sum(not c['passed'] for c in checks)}));return 0 if passed else 2
if __name__=='__main__':raise SystemExit(main())
