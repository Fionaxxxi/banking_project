"""Archive verified M1 sources and evidence pointers without local credentials."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'outputs/upgrade/m1-final-20261022-qwen37'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    report = json.loads((OUT/'report.json').read_text(encoding='utf-8'))
    assert report['release_eligible'] and all(c['passed'] for c in report['checks'])
    frozen = json.loads((ROOT/'datasets/finance_en_v1/evaluation/runs/en_m1_performance_qwen37/runtime_snapshot.json').read_text())
    assert all(sha(ROOT/p) == value for p, value in frozen['code_sha256'].items())
    excluded = {'node_modules', '__pycache__', '.nuxt', '.output', '.git', '.cache', 'data', 'logs', 'uploads', 'storage_data', 'dist', 'build', '.venv'}
    suffixes = {'.py', '.vue', '.ts', '.js', '.mjs', '.cjs', '.json', '.md', '.yml', '.yaml', '.sql', '.html', '.css', '.scss', '.toml', '.ini', '.txt'}
    files = set()
    for folder in ('agent', 'toolset', 'data-pipeline', 'data-persistence', 'web', 'deploy', 'eval', 'evals', 'docs'):
        for path in (ROOT/folder).rglob('*'):
            relative = path.relative_to(ROOT)
            if not path.is_file() or excluded.intersection(relative.parts) or '.env' in path.name.lower():
                continue
            if path.suffix in suffixes or path.name.startswith('Dockerfile'):
                files.add(relative.as_posix())
    files.add('README.md')
    manifest = {p: sha(ROOT/p) for p in sorted(files)}
    with zipfile.ZipFile(OUT/'source_snapshot.zip', 'x', zipfile.ZIP_DEFLATED) as archive:
        for path in manifest:
            archive.write(ROOT/path, path)
    with zipfile.ZipFile(OUT/'source_snapshot.zip') as archive:
        assert set(archive.namelist()) == set(manifest)
        assert all(hashlib.sha256(archive.read(p)).hexdigest() == value for p, value in manifest.items())
    evidence = dict(report['artifact_sha256'])
    for folder in ('en_m1_candidate_v3', 'en_m1_performance_qwen37', 'en_m1_control_qwen37_paired'):
        for path in (ROOT/'datasets/finance_en_v1/evaluation/runs'/folder).rglob('*'):
            if path.is_file() and path.suffix in {'.json', '.jsonl'}:
                evidence[path.relative_to(ROOT).as_posix()] = sha(path)
    evidence['outputs/upgrade/m1-final-20261022-qwen37/report.json'] = sha(OUT/'report.json')
    result = dict(stage='M1', release_eligible=True, source_sha256=manifest, evidence_sha256=evidence,
                  source_archive_sha256=sha(OUT/'source_snapshot.zip'),
                  validation='Every archived source byte verified; frozen measured product code matches restored live M1 files. Environment files excluded.',
                  command='python deploy/upgrade_acceptance.py --stage M1 --run-id m1-final-20261022-qwen37 --browser-report outputs/upgrade/m1-browser-history-v3-2026-10-22T01-07-18-037Z/observations.json --workflow-report outputs/upgrade/m1-enterprise-2026-10-22T01-18-47-391Z/observations.json --workflow-report datasets/m1_acceptance/m1-workflow-ee03f1c2cf.json')
    (OUT/'archive_manifest.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(dict(sources=len(manifest), evidence_files=len(evidence), source_archive_sha256=result['source_archive_sha256'])))


if __name__ == '__main__':
    main()
