"""Extract the complete immutable M1 control (including non-Python assets)."""
import argparse,hashlib,json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def sha(data):return hashlib.sha256(data).hexdigest()
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--verify',action='store_true');args=parser.parse_args()
    target=ROOT/'.tmp/m2-m1-control';manifest=ROOT/'datasets/m2_acceptance/m1-control-manifest.json'
    if args.verify:
        data=json.loads(manifest.read_text());assert all(sha((target/p).read_bytes())==h for p,h in data['files'].items());print('Existing isolated M1 control verified');return
    assert not target.exists(),'Existing control/evidence is preserved; use --verify'
    archive=ROOT/'outputs/upgrade/m1-final-20261022-qwen37/source_snapshot.zip'
    prefixes=('agent/','toolset/','data-pipeline/','data-persistence/storage/','data-persistence/services/')
    target.mkdir(parents=True);records={}
    with zipfile.ZipFile(archive) as source:
        for name in source.namelist():
            if not name.startswith(prefixes) or '.env' in Path(name).name.lower():continue
            path=(target/name).resolve();assert target.resolve() in path.parents
            data=source.read(name);path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data);records[name]=sha(data)
    manifest.parent.mkdir(parents=True,exist_ok=True);assert not manifest.exists()
    manifest.write_text(json.dumps(dict(archive_sha256=sha(archive.read_bytes()),files=records),indent=2),encoding='utf-8');print('Complete immutable M1 control prepared:',len(records))
if __name__=='__main__':main()
