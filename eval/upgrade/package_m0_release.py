"""Package already executed and explicitly reviewed M0 evidence; never run model calls."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'eval'))
from upgrade.runner import source_manifest

BASE=ROOT/'datasets/finance_en_v1'
CURRENT=BASE/'evaluation/runs/en_m0_acceptance_current'
OUT=ROOT/'outputs/upgrade/m0-final-20261021'
EVIDENCE=OUT/'evidence'
EVIDENCE.mkdir(parents=True,exist_ok=True)


def write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


def reference(path):
    return {'path':path.relative_to(ROOT).as_posix(),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}


def copy(source,name=None):
    dest=EVIDENCE/(name or source.name)
    shutil.copyfile(source,dest)
    return dest


summary=json.loads((CURRENT/'summary.json').read_text(encoding='utf8'))
q=summary['quality']['overall'];perf=summary['performance']
assert summary['quality']['complete'] and q['strict_grounded_correct']==59
assert perf['complete'] and perf['recorded']==perf['semantically_reviewed']==perf['correct_answer_latency']['n']==24
thresholds=json.loads((BASE/'repairs/native_preservation_v2/acceptance_thresholds.json').read_text(encoding='utf8'))
assert perf['all_responses']['p95_ms']<=thresholds['direct_rag_p95_absolute_ms']
assert summary['paired_comparison']['citation_noninferiority_pass']
assert json.loads((EVIDENCE/'source-lineage-audit.json').read_text())['all_pass']
browser=copy(ROOT/'outputs/upgrade/m0-browser-native-v6/observations.json','browser-observations.json')
observations=json.loads(browser.read_text(encoding='utf8'))['results']
assert len(observations)==20 and all(r['status']=='pass' for r in observations)
for name in ('summary.json','quality_raw.jsonl','adjudications.json','selection_lineage.json','paired_comparison.json',
             'performance_raw.jsonl','performance_attempts.jsonl','performance_adjudications.json','performance_attempt_adjudications.json','performance_selection_lineage.json'):
    copy(CURRENT/name)
runtime=EVIDENCE/'runtime_profiles';runtime.mkdir(exist_ok=True)
performance_run=BASE/'evaluation/runs/en_m0_performance_v9'
shutil.copyfile(performance_run/'runtime_snapshot.json',runtime/'performance-initial-snapshot.json')
shutil.copytree(performance_run/'resume_profiles',runtime/'performance-resumes',dirs_exist_ok=True)
shutil.copytree(performance_run/'adjudication_history',EVIDENCE/'performance_adjudication_history',dirs_exist_ok=True)
for round_name in ('en_native_v4','en_m0_repair_v5','en_m0_repair_v6','en_m0_repair_v7','en_m0_repair_v8','en_m0_repair_v10','en_m0_repair_v11'):
    source=BASE/'evaluation/runs'/round_name
    dest=runtime/'quality'/round_name;dest.mkdir(parents=True,exist_ok=True)
    for name in ('runtime_snapshot.json','quality_raw.jsonl','adjudications.json','selection.json'):
        if (source/name).exists():shutil.copyfile(source/name,dest/name)
    if (source/'resume_profiles').exists():shutil.copytree(source/'resume_profiles',dest/'resume_profiles',dirs_exist_ok=True)
for name in ('component-minimax-warmup-junit.xml','financial-query-constraints-junit.xml','services-junit.xml','browser-v6-state-cleanup.json'):
    copy(BASE/'repairs/native_preservation_v2'/name)
copy(BASE/'evaluation/runs/en_m0_repair_v5/corpus_preflight.json')
copy(BASE/'manifest.json','corpus-manifest.json')
copy(BASE/'evaluation/benchmark_v1.json')
copy(ROOT/'outputs/upgrade/browser-session-isolation-20261020/results.json','browser-session-isolation.json')
for name in ('followup-2024.png','plan-approved.png','plan-awaiting-approval.png','opened-original.png'):
    copy(ROOT/'outputs/upgrade/m0-browser-native-v6'/name)
model_source=BASE/'repairs/native_preservation_v2/minimax-model-component-20261021-v3/model_baseline.json'
model=json.loads(model_source.read_text(encoding='utf8'))
assert model['requested_model']=='MiniMax-M2.5' and model['completed_all_cases'] and all(r['status']=='pass' for r in model['results'])
model.pop('endpoint_host',None)
write(EVIDENCE/'model_baseline.json',model)
authorization=EVIDENCE/'review-authorization.json'
write(authorization,{'source':'user_message','instruction':'标准依据由你来判定是否回答正确，溯源是否准确等，现在开始正式测试集和质量／性能基线的建立'})
review=EVIDENCE/'delegated-review.json'
evidence_manifest=EVIDENCE/'evidence_manifest.json'
write(evidence_manifest,[reference(path) for path in sorted(EVIDENCE.rglob('*')) if path.is_file() and path not in {review,evidence_manifest}])
write(review,{
    'mode':'user_delegated_agent','reviewer':'Codex','reviewed_at':datetime.now(timezone.utc).isoformat(),
    'decision':'approved','independent_human_review':False,
    'evidence_manifest':reference(evidence_manifest),
    'quality':'59 primary cases explicitly reviewed against original evidence; 46 answerable and 13 absent facts; EN-066 quarantined; 20 holdout cases untouched.',
    'sources':f"29 original hashes and {q['citations']} citation identities/returned locators/source URLs verified; semantic supporting citations {q['supporting_citations']}/{q['answerable_citations']}.",
    'synthetic_labels':'Original E/A/B/T2 MD/CSV, native/rotated PDF and rendered table labels reviewed; raw numbers, full scales and parentheses retained. OCR accuracy is not claimed.',
    'browser':'20 recorded checks including cleanup passed. Reviewed followup screenshot: 2024 1000 CNY 10000. Reviewed approval screenshot: explicit approved transition. Session isolation and logical/physical deletion observations retained.',
    'performance':'24 latest prespecified requests reviewed. Earlier failed attempts and timings retained separately. Mixed GLM/MiniMax and targeted repair; no uniform-model or independent-holdout claim.',
    'limitations':['Development regression after iterative repairs; retained valid historical responses by user instruction.',
        'Performance is a resumed mixed-model workload, not a fresh uniform MiniMax benchmark or a same-model noninferiority experiment.',
        'Prior quota and semantic failures remain in all-attempt availability statistics; passing repaired requests does not erase service outages.',
        'DOCX/MD fine-grained positions, regional OCR/vision and Wiki are later-stage work.'],
})
cases=json.loads((ROOT/'evals/upgrade/baseline_cases.json').read_text(encoding='utf8'))
baseline=[]
for case in cases:
    matched=[r for r in observations if r['id'].startswith(case['id']+'-')]
    assert matched,case['id']
    baseline.append({'case_id':case['id'],'artifact':reference(browser),
                     'assertions':{r['id']:r['status']=='pass' for r in matched}})
source=source_manifest()
write(OUT/'source_manifest.json',source)
with zipfile.ZipFile(OUT/'source_snapshot.zip','w',zipfile.ZIP_DEFLATED) as archive:
    for item in source:
        path=ROOT/item['path']
        assert hashlib.sha256(path.read_bytes()).hexdigest()==item['sha256']
        archive.write(path,item['path'])
with zipfile.ZipFile(OUT/'fixtures_snapshot.zip','w',zipfile.ZIP_DEFLATED) as archive:
    fixture_root=(ROOT/'evals/upgrade').resolve()
    for item in json.loads((fixture_root/'fixtures.json').read_text(encoding='utf8')):
        path=(fixture_root/item['path']).resolve()
        assert fixture_root in path.parents and hashlib.sha256(path.read_bytes()).hexdigest()==item['sha256']
        archive.write(path,path.relative_to(ROOT).as_posix())
receipt={'schema_version':'knowledge.m0.release_receipt.v2',
    'source_manifest_sha256':hashlib.sha256(json.dumps(source,sort_keys=True).encode()).hexdigest(),
    'fixtures_manifest_sha256':hashlib.sha256((ROOT/'evals/upgrade/fixtures.json').read_bytes()).hexdigest(),
    'baseline_cases':baseline,'quality_review':{'mode':'user_delegated_agent','reviewer':'Codex',
        'reviewed_at':datetime.now(timezone.utc).isoformat(),'decision':'approved','artifact':reference(review),'authorization':reference(authorization)},
    'quality':reference(EVIDENCE/'summary.json'),'performance':{'sample_size':24,'direct_rag_p95_ms':perf['all_responses']['p95_ms'],
        'artifact':reference(EVIDENCE/'summary.json')},'thresholds':thresholds}
write(OUT/'release_receipt.json',receipt)
print('Packaged explicitly reviewed evidence and current source snapshot; run the acceptance entry point to determine release eligibility.')
