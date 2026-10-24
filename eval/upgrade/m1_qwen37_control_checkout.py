"""Fresh fenced M0 control checkout; never reuse the earlier M1 backup."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'outputs/upgrade/m1-qwen37-control-checkout-20261022'
ARCHIVE=ROOT/'outputs/upgrade/m0-final-20261021/source_snapshot.zip'
# Shared transport configuration is held equal between candidate and control.
COMMON={'agent/agent/llm/llm_client.py','agent/agent/config/settings.py'}
def sha(data):return hashlib.sha256(data).hexdigest()
def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['activate','restore']);args=parser.parse_args()
    manifest=OUT/'manifest.json'
    if args.action=='activate':
        assert not OUT.exists(),'A fresh backup is required; never overwrite an earlier control backup'
        OUT.mkdir(parents=True)
        records=[]
        with zipfile.ZipFile(ARCHIVE) as archive:
            for name in archive.namelist():
                if name in COMMON or not name.endswith('.py') or '/tests/' in name or not name.startswith(('agent/agent/','agent/app.py','toolset/','data-pipeline/','data-persistence/')):continue
                target=(ROOT/name).resolve();assert ROOT.resolve() in target.parents
                old=archive.read(name);current=target.read_bytes()
                if current==old:continue
                backup=OUT/name;backup.parent.mkdir(parents=True,exist_ok=True);backup.write_bytes(current)
                records.append(dict(path=name,m0_sha256=sha(old),m1_sha256=sha(current)))
            data=dict(status='backed_up',archive_sha256=sha(ARCHIVE.read_bytes()),common_transport={p:sha((ROOT/p).read_bytes()) for p in sorted(COMMON)},records=records)
            manifest.write_text(json.dumps(data,indent=2),encoding='utf-8')
            written=[]
            try:
                for row in records:
                    assert sha((ROOT/row['path']).read_bytes())==row['m1_sha256']
                    (ROOT/row['path']).write_bytes(archive.read(row['path']));written.append(row)
            except BaseException:
                for row in written:(ROOT/row['path']).write_bytes((OUT/row['path']).read_bytes())
                raise
        data['status']='activated';manifest.write_text(json.dumps(data,indent=2),encoding='utf-8')
        print('M0 business control activated with fresh M1 backup:',len(records))
    else:
        data=json.loads(manifest.read_text(encoding='utf-8'));assert data['status']=='activated'
        for row in data['records']:
            assert sha((ROOT/row['path']).read_bytes())==row['m0_sha256'],row['path']
            assert sha((OUT/row['path']).read_bytes())==row['m1_sha256'],row['path']
        for path,value in data['common_transport'].items():assert sha((ROOT/path).read_bytes())==value,path
        for row in data['records']:(ROOT/row['path']).write_bytes((OUT/row['path']).read_bytes())
        data['status']='restored';manifest.write_text(json.dumps(data,indent=2),encoding='utf-8')
        print('Latest M1 source restored and verified:',len(data['records']))
if __name__=='__main__':main()
