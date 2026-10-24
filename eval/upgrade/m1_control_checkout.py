"""Temporarily restore only M0 business Python files, preserving all M1 work."""
import argparse,hashlib,json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'outputs/upgrade/m1-control-checkout'
ARCHIVE=ROOT/'outputs/upgrade/m0-final-20261021/source_snapshot.zip'
p=argparse.ArgumentParser();p.add_argument('action',choices=['activate','restore']);args=p.parse_args()
def sha(data):return hashlib.sha256(data).hexdigest()
if args.action=='activate':
    if (OUT/'manifest.json').exists():
        data=json.loads((OUT/'manifest.json').read_text())
        with zipfile.ZipFile(ARCHIVE) as z:
            for row in data['records']:
                assert sha((ROOT/row['path']).read_bytes())==row['m1_sha256'],row['path']
            for row in data['records']:(ROOT/row['path']).write_bytes(z.read(row['path']))
        print('Resumed the same M0 control source without replacing the preserved M1 backup.')
        raise SystemExit(0)
    OUT.mkdir(parents=True,exist_ok=False);records=[]
    with zipfile.ZipFile(ARCHIVE) as z:
        for name in z.namelist():
            if not name.endswith('.py') or '/tests/' in name or not name.startswith(('agent/agent/','agent/app.py','toolset/','data-pipeline/','data-persistence/')):continue
            target=ROOT/name;old=z.read(name);current=target.read_bytes()
            if old==current:continue
            backup=OUT/name;backup.parent.mkdir(parents=True,exist_ok=True);backup.write_bytes(current)
            records.append({'path':name,'m0_sha256':sha(old),'m1_sha256':sha(current)})
            target.write_bytes(old)
    (OUT/'manifest.json').write_text(json.dumps({'archive_sha256':sha(ARCHIVE.read_bytes()),'records':records},indent=2))
    print('M0 business code restored for a same-model control; preserved M1 files:',len(records))
else:
    data=json.loads((OUT/'manifest.json').read_text())
    for row in data['records']:
        assert sha((ROOT/row['path']).read_bytes())==row['m0_sha256'],row['path']
        assert sha((OUT/row['path']).read_bytes())==row['m1_sha256'],row['path']
    for row in data['records']:(ROOT/row['path']).write_bytes((OUT/row['path']).read_bytes())
    print('All preserved M1 source files restored without discarding any work.')
