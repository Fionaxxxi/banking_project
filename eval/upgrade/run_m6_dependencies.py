"""Authorized live dependency probes and original-byte/fixture cleanup gates."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m6-health-http','exec'))
run='m6-dependencies-20261023';checks=[]
health=expect('authorized-deep-health',call('admin','/admin/health/dependencies',admin=True),200)
required={'postgres','redis','milvus','object_store'}
checks.append({'name':'all-four-real-dependencies-ready','passed':health['status']=='ready' and required<=set(health['components']) and all(health['components'][k]['status']=='up' for k in required)})
cat=catalog();records=json.loads((ROOT/'datasets/finance_en_v1/manifest.json').read_text(encoding='utf-8'))['records']
for item in records:
    with cat.transaction() as cur:
        row=cur.execute("SELECT v.content_hash,v.object_key FROM knowledge_documents d JOIN knowledge_versions v ON v.tenant_id=d.tenant_id AND v.doc_id=d.doc_id AND v.version=d.active_version WHERE d.tenant_id='default' AND d.doc_id=%s AND d.status='active' AND v.status='active'",(item['id'],)).fetchone()
    checks.append({'name':item['id']+'-original-bytes-unchanged','passed':bool(row) and row['content_hash']==item['sha256'] and hashlib.sha256(cat.objects.get_bytes(row['object_key'])).hexdigest()==item['sha256']})
with cat.transaction() as cur:
    active=cur.execute("SELECT count(*) AS n FROM knowledge_documents WHERE tenant_id='default' AND status='active'").fetchone()['n']
checks.append({'name':'exactly29-active-documents-after-fixture-cleanup','passed':active==29})
protocol=ROOT/'datasets/m6_acceptance/frozen_protocol.json'
extra_hashes={}
for name in ['physical_cleanup.json','restore_database_cleanup.json','cleanup.json']:
    path=protocol.parent/name
    data=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    passed=data.get('passed') is True if name!='cleanup.json' else bool(data.get('checks')) and all(c['passed'] for c in data['checks']) and data.get('cleanup_errors')==[]
    checks.append({'name':name+'-verified','passed':bool(passed)})
    if path.exists():extra_hashes[name]=hashlib.sha256(path.read_bytes()).hexdigest()
result={'protocol_sha256':hashlib.sha256(protocol.read_bytes()).hexdigest(),'passed':all(c['passed'] for c in checks),
        'checks':checks,'dependencies':health,'active_documents':active,'preserved_originals':len(records),'cleanup_evidence_sha256':extra_hashes}
(ROOT/'datasets/m6_acceptance/cleanup_original_integrity.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({'passed':result['passed'],'checks':len(checks),'active':active}))
