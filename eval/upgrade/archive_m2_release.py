"""Archive verified M2 sources and evidence pointers without local credentials."""
import hashlib
import json
import os
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'outputs/upgrade/m2-final-20261023-qwenmax'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    report = json.loads((OUT/'report.json').read_text(encoding='utf-8'))
    assert report['release_eligible'] and all(c['passed'] for c in report['checks'])
    profiles=ROOT/'datasets/finance_en_v1/evaluation/runs/en_m2_performance_qwenmax/resume_profiles'
    frozen = json.loads(sorted(profiles.glob('*.json'))[-1].read_text())
    assert all(sha(ROOT/p) == value for p, value in frozen['code_sha256'].items())
    excluded = {'node_modules', '__pycache__', '.nuxt', '.output', '.git', '.cache', 'data', 'logs', 'uploads', 'storage_data', 'dist', 'build', '.venv'}
    suffixes = {'.ps1', '.py', '.vue', '.ts', '.js', '.mjs', '.cjs', '.json', '.md', '.yml', '.yaml', '.sql', '.html', '.css', '.scss', '.toml', '.ini', '.txt'}
    files = set()
    for folder in ('agent', 'toolset', 'data-pipeline', 'data-persistence', 'web', 'deploy', 'eval', 'evals', 'docs'):
        for directory, directories, filenames in os.walk(ROOT/folder):
            # Prune before descent: visiting hundreds of thousands of dependency
            # files merely to discard them makes Windows release archiving stall.
            directories[:] = [name for name in directories if name not in excluded]
            for filename in filenames:
                path=Path(directory)/filename;relative=path.relative_to(ROOT)
                if '.env' in filename.lower():continue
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
    for folder in ('en_m2_candidate_qwen37', 'en_m2_performance_qwenmax', 'en_m2_control_qwenmax_m1'):
        for path in (ROOT/'datasets/finance_en_v1/evaluation/runs'/folder).rglob('*'):
            if path.is_file() and path.suffix in {'.json', '.jsonl'}:
                evidence[path.relative_to(ROOT).as_posix()] = sha(path)
    for folder in ('datasets/m2_acceptance','outputs/upgrade/m2-development','outputs/upgrade/m2-browser','outputs/upgrade/m2-browser-locations','outputs/upgrade/m2-browser-review-route','outputs/upgrade/m2-browser-review-route-v2'):
        for path in (ROOT/folder).rglob('*'):
            if path.is_file():evidence[path.relative_to(ROOT).as_posix()]=sha(path)
    evidence['outputs/upgrade/m2-final-20261023-qwenmax/report.json'] = sha(OUT/'report.json')
    result = dict(stage='M2', release_eligible=True, source_sha256=manifest, evidence_sha256=evidence,
                  source_archive_sha256=sha(OUT/'source_snapshot.zip'),
                  validation='Every archived source byte verified; frozen measured product code matches restored live M2 files. Environment files excluded.',
                  command='python deploy/upgrade_acceptance.py --stage M2 --run-id m2-final-20261023-qwenmax --live-report datasets/m2_acceptance/m2-11723233f4f3-live.json --live-report datasets/m2_acceptance/m2-formats-82a62e2af1.json --live-report datasets/m2_acceptance/m2-recovery-35fd025fd4.json')
    (OUT/'archive_manifest.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(dict(sources=len(manifest), evidence_files=len(evidence), source_archive_sha256=result['source_archive_sha256'])))


if __name__ == '__main__':
    main()
