"""Archive final checked sources and evidence pointers; never include credentials."""
import hashlib,json,os,zipfile,argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
parser=argparse.ArgumentParser();parser.add_argument('--run-id',required=True);args=parser.parse_args()
assert args.run_id and all(c.isalnum() or c in '-_' for c in args.run_id)
OUT=ROOT/'outputs/upgrade'/args.run_id
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    report=json.loads((OUT/'report.json').read_text(encoding='utf-8'));assert report['release_eligible'] and all(c['passed'] for c in report['checks'])
    for name in ['final-runtime.json','final-web-runtime.json']:
        measured=json.loads((ROOT/'datasets/m6_acceptance'/name).read_text(encoding='utf-8'))
        assert all(sha(ROOT/p)==h for p,h in measured['code_sha256'].items())
    excluded={'node_modules','__pycache__','.nuxt','.output','.git','.cache','data','logs','uploads','storage_data','dist','build','.venv','.tmp','tmp'}
    suffixes={'.ps1','.py','.vue','.ts','.js','.mjs','.cjs','.json','.md','.yml','.yaml','.sql','.html','.css','.scss','.toml','.ini','.txt'}
    files=set()
    for folder in ('agent','toolset','data-pipeline','data-persistence','web','deploy','eval','evals','docs'):
        for directory,dirs,names in os.walk(ROOT/folder):
            dirs[:]=[d for d in dirs if d not in excluded]
            for name in names:
                p=Path(directory)/name
                if '.env' in name.lower():continue
                if p.suffix in suffixes or name.startswith('Dockerfile'):files.add(p.relative_to(ROOT).as_posix())
    files.add('README.md');sources={p:sha(ROOT/p) for p in sorted(files)}
    with zipfile.ZipFile(OUT/'source_snapshot.zip','x',zipfile.ZIP_DEFLATED) as z:
        for p in sources:z.write(ROOT/p,p)
    with zipfile.ZipFile(OUT/'source_snapshot.zip') as z:
        assert set(z.namelist())==set(sources) and all(hashlib.sha256(z.read(p)).hexdigest()==h for p,h in sources.items())
    evidence=dict(report['artifact_sha256'])
    for p in (ROOT/'datasets/m6_acceptance').rglob('*'):
        if p.is_file():evidence[p.relative_to(ROOT).as_posix()]=sha(p)
    for p in [OUT/'report.json',ROOT/'datasets/m3_acceptance/browser/chart.pdf']:
        evidence[p.relative_to(ROOT).as_posix()]=sha(p)
    result=dict(stage='M6',release_eligible=True,broad_release_eligible=False,source_sha256=sources,evidence_sha256=evidence,source_archive_sha256=sha(OUT/'source_snapshot.zip'),
        validation='Every archived source byte verified; final backend and actual deployed Web source hashes match. Environment files, browser session state and credentials excluded.',
        command='python deploy/upgrade_acceptance.py --stage M6 --run-id '+args.run_id)
    (OUT/'archive_manifest.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'sources':len(sources),'evidence_files':len(evidence),'source_archive_sha256':result['source_archive_sha256']}))
if __name__=='__main__':main()
