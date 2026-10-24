"""Derived cell dependencies expire and physically clean up with attachments."""
from pathlib import Path
import json,time
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m3-expiry-helpers','exec'))
run='m3-expiry-'+uuid4().hex[:10];owned=[];checks=[];cat=catalog()
try:
    context=expect('attachment-context',call('alice','/knowledge/attachment-contexts',{}),201)
    kb=expect('attachment-library',call('alice','/knowledge/libraries',dict(name=run,source_scope='attachment',context_id=context['context_id'],expires_at_ms=context['expires_at_ms'],idempotency_key=run)),201)['knowledge_base_id'];owned.append(kb)
    doc=expect('upload',upload(kb,'xlsx',(ROOT/'datasets/m3_acceptance/browser/finance.xlsx').read_bytes(),filename='expiry.xlsx'),202);wait_job(doc['job_id'])
    cells=expect('cells',call('alice','/knowledge/documents/'+doc['document_id']+'/cells',dict(metric='Revenue')),200)
    ids=[c['evidence_id'] for c in cells['candidates']]
    calculation=expect('calculation',call('alice','/knowledge/calculations',dict(operation='sum',evidence_ids=ids)),200)
    expect('private-derived-cannot-share',call('alice','/knowledge/artifacts/check',dict(artifact_ids=[calculation['evidence_id']],share=True)),403)
    with cat.transaction() as cur:
        cur.execute('SELECT object_key FROM knowledge_m3_artifacts WHERE tenant_id=%s AND actor_id=%s',('default',run+'-alice'));keys=[r['object_key'] for r in cur.fetchall()]
        cur.execute('UPDATE knowledge_bases SET expires_at_ms=0 WHERE tenant_id=%s AND kb_id=%s',('default',kb))
    expect('expired-derived-denied',call('alice','/knowledge/derived/'+calculation['evidence_id']),404)
    expect('expired-cell-cannot-calculate',call('alice','/knowledge/calculations',dict(operation='sum',evidence_ids=ids)),404)
    cat.expire_attachments()
    with cat.transaction() as cur:
        cur.execute("SELECT id FROM platform_jobs WHERE resource_id=%s AND job_type='knowledge_deletion'",(doc['document_id'],));jid=cur.fetchone()['id']
    wait_job(jid)
    for key in keys:
        try:cat.objects.get_bytes(key)
        except Exception as exc:assert getattr(exc,'code',None)=='NoSuchKey'
        else:raise AssertionError('expired derived object remains')
    checks.append(dict(name='expired-attachment-derived-bytes-cleaned',passed=True))
finally:
    errors=[]
    for kid in owned:
        try:call('alice','/knowledge/libraries/'+kid,method='DELETE')
        except Exception as exc:errors.append(type(exc).__name__)
    p=ROOT/'datasets/m3_acceptance';p.mkdir(exist_ok=True)
    (p/(run+'.json')).write_text(json.dumps(dict(checks=checks,cleanup_errors=errors),indent=2),encoding='utf-8')
print(json.dumps(dict(run_id=run,passed=len(checks))))
