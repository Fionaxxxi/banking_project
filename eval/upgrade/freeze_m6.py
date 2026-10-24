"""Freeze M6 inputs before candidate requests; refuse to overwrite the receipt."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    benchmark = ROOT / 'datasets/finance_en_v1/evaluation/benchmark_v1.json'
    cases = json.loads(benchmark.read_text(encoding='utf-8'))['cases']
    holdout = {c['id'] for c in cases if c['split'] == 'holdout'}
    exposures = []
    for path in (benchmark.parent / 'runs').rglob('*raw.jsonl'):
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get('case_id') in holdout:
                exposures.append({'path': path.relative_to(ROOT).as_posix(), 'case_id': row['case_id']})
    receipt = {
        'stage': 'M6', 'frozen_at': datetime.now(timezone.utc).isoformat(),
        'benchmark_sha256': digest(benchmark),
        'thresholds_sha256': digest(ROOT/'evals/upgrade/thresholds.json'),
        'B0': 'Current M5 accepted source; frozen before M6 implementation.',
        'Bm': {'path': 'outputs/upgrade/m5-final-20261023-qwen37-v2/source_snapshot.zip',
               'sha256': digest(ROOT/'outputs/upgrade/m5-final-20261023-qwen37-v2/source_snapshot.zip')},
        'source_sha256': {p.relative_to(ROOT).as_posix(): digest(p)
                          for folder in ('agent/agent', 'toolset', 'data-pipeline', 'web/src', 'web/server', 'deploy')
                          for p in sorted((ROOT/folder).rglob('*'))
                          if p.is_file() and not any(x in p.parts for x in ('node_modules','__pycache__','.git','data'))
                          and p.suffix in {'.py','.ts','.vue','.json','.sql','.yml','.ps1'}
                          and '.env' not in p.name.lower()},
        'development_case_ids': [c['id'] for c in cases if c['split']=='development' and c['id']!='EN-066'],
        'holdout_case_ids': sorted(holdout), 'prior_holdout_exposures': exposures,
        'holdout_scope': 'Case-level only; shared source documents, Codex delegated review, no independent blinding.',
        'gates': {
            'deterministic_pass_rate': 1, 'safety_pass_rate': 1, 'published_lineage_rate': 1,
            'holdout_grounded_correct_min': 0.95,
            'fact_citation_max_drop_percentage_points': 2,
            'paired_95_percent_CI_required_for_broad_release': True,
            'direct_rag_p95_max_baseline_ratio': 1.15, 'direct_rag_p95_absolute_ms': 51907.03,
            'performance_pairs': 24, 'concurrency': [1,2,4],
            'all_failure_attempts_retained': True,
        },
        'required_evidence': ['full_regression','holdout_source_review','matched_performance',
            'concurrency_stability','database_restore','object_restore','index_restore',
            'queue_replay_recovery','enterprise_rollout_rollback','personal_rollout_rollback',
            'browser_review','cleanup_original_integrity','cost_report'],
        'release_policy': 'Any missing gate blocks acceptance. Insufficient paired CI permits explicitly restricted gray release only; never broad release.',
    }
    target=ROOT/'evals/upgrade/m6/frozen_protocol.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('x', encoding='utf-8') as stream:
        json.dump(receipt,stream,ensure_ascii=False,indent=2)
    print(json.dumps({'frozen_protocol_sha256':digest(target),'sources':len(receipt['source_sha256']),
                      'holdout_cases':len(holdout),'prior_exposures':len(exposures)}))

if __name__=='__main__':
    main()
