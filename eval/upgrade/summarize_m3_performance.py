"""Summarize the frozen remaining-only matrix without dropping slow requests."""
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'datasets/finance_en_v1/evaluation/runs'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    matrix_path = ROOT / 'evals/upgrade/m3/final_two_model_matrix.json'
    matrix = json.loads(matrix_path.read_text(encoding='utf-8'))
    inputs = {matrix_path.relative_to(ROOT).as_posix(): sha(matrix_path)}
    loaded = {}
    for name in set(matrix['candidate_runs'].values()) | {matrix['control_run']}:
        path = BASE / name / 'performance_raw.jsonl'
        attempts = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        loaded[name] = (attempts, {r['request_id']: r for r in attempts})
        inputs[path.relative_to(ROOT).as_posix()] = sha(path)
    candidates = {rid: loaded[name][1][rid] for rid, name in matrix['candidate_runs'].items()}
    controls = loaded[matrix['control_run']][1]
    assert set(candidates) == set(controls) == set(matrix['request_models'])
    assert all(candidates[rid]['model'] == controls[rid]['model'] == model
               for rid, model in matrix['request_models'].items())

    def stats(records):
        times = sorted(r['elapsed_ms'] for r in records)
        return dict(count=len(times), p95_ms=times[math.ceil(.95 * len(times)) - 1],
                    max_ms=times[-1], mean_ms=round(sum(times) / len(times), 2))

    def group(ids):
        a = stats([candidates[rid] for rid in ids])
        b = stats([controls[rid] for rid in ids])
        return dict(candidate=a, control=b, p95_ratio=a['p95_ms'] / b['p95_ms'])

    result = dict(
        protocol='Prespecified completion-based amendment: 22 completed pairs retained; only 2 remaining pairs measured with final model. Not a uniform-model 24-pair experiment.',
        pooled_matched_workload=group(list(candidates)),
        model_strata={model: group([rid for rid, m in matrix['request_models'].items() if m == model])
                      for model in sorted(set(matrix['request_models'].values()))},
        retained_runs={name: dict(total_attempts=len(attempts), latest_requests=len(latest),
                                 all_attempt_timing=stats(attempts),
                                 failed_attempts=sum(r.get('response', {}).get('status') != 'success' for r in attempts))
                       for name, (attempts, latest) in loaded.items()},
        input_sha256=inputs,
        limits=matrix['thresholds'],
        note='No latency outliers removed. Small model strata n=3 and n=2 are descriptive only. The full historical M3 old-model run remains available, including 21 measurements not used in the matched matrix.')
    path = ROOT / 'datasets/m3_acceptance/performance_summary.json'
    path.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
