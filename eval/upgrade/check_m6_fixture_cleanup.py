"""Read-only physical object/vector/lexical reclamation checks for exact fixture IDs."""
import json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m6-cleanup-check','exec'))
from minio.error import S3Error
out=ROOT/'datasets/m6_acceptance';kids=set()
for name in ['live.json','concurrency-state.json','recovery.json']:
    data=json.loads((out/name).read_text(encoding='utf-8'))
    kids.update(e['kb'] for e in data['scopes'].values())
kids.add(json.loads((out/'visual.json').read_text(encoding='utf-8'))['kb'])
cat=catalog();checks=[];index.connect()
with cat.transaction() as cur:
    versions=cur.execute('SELECT v.* FROM knowledge_versions v JOIN knowledge_documents d USING(tenant_id,doc_id) WHERE d.kb_id=ANY(%s)',(list(kids),)).fetchall()
for v in versions:
    checks.append({'name':v['version_id']+'-tombstoned','passed':v['status']=='deleted'})
    keys={v[k] for k in ['object_key','projection_key'] if v[k]}
    with cat.transaction() as cur:
        artifacts=cur.execute('SELECT object_key FROM knowledge_m3_artifacts WHERE tenant_id=%s AND sources @> %s::jsonb',(v['tenant_id'],json.dumps([{'document_version_id':v['version_id']}]))).fetchall()
    keys.update(r['object_key'] for r in artifacts)
    for key in keys:
        missing=False
        try:cat.objects.get_bytes(key)
        except S3Error as exc:
            if exc.code!='NoSuchKey':raise
            missing=True
        checks.append({'name':v['version_id']+'-object-'+hashlib.sha256(key.encode()).hexdigest()[:12]+'-reclaimed','passed':missing})
    checks.append({'name':v['version_id']+'-lexical-reclaimed','passed':not index.version_directory(v['version_id']).exists()})
    if str(v['collection_name']).startswith('kv_'):
        checks.append({'name':v['version_id']+'-vector-reclaimed','passed':not index.utility.has_collection(v['collection_name'],using='knowledge')})
result={'checks':checks,'passed':bool(versions) and all(c['passed'] for c in checks),'fixture_libraries':len(kids),'fixture_versions':len(versions)}
(out/'physical_cleanup.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({'passed':result['passed'],'libraries':len(kids),'versions':len(versions),'checks':len(checks)}))
assert result['passed']
