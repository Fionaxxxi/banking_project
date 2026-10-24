"""Enterprise cell ACL revocation and new-proof recovery against real storage."""
from pathlib import Path
import json,time
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m3-enterprise-helpers','exec'))
run='m3-enterprise-'+uuid4().hex[:10];owned=[];checks=[];cat=catalog()
try:
    kb=expect('enterprise-library',call('alice','/knowledge/libraries',dict(name=run,source_scope='enterprise',idempotency_key=run),admin=True),201)['knowledge_base_id'];owned.append(kb)
    boundary=uuid4().hex;content=(ROOT/'datasets/m3_acceptance/browser/finance.xlsx').read_bytes()
    raw=(f'--{boundary}\r\nContent-Disposition: form-data; name="idempotency_key"\r\n\r\nsource\r\n--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="enterprise.xlsx"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()+content+f'\r\n--{boundary}--\r\n'.encode(),'multipart/form-data; boundary='+boundary)
    doc=expect('enterprise-upload',call('alice',f'/knowledge/libraries/{kb}/documents',raw=raw,admin=True),202);wait_job(doc['job_id'])
    did=doc['document_id'];route='/knowledge/documents/'+did+'/cells'
    # Owner can read the enterprise source; a library policy still needs admin.
    original=expect('enterprise-cells',call('alice',route,dict(metric='Revenue')),200)
    expect('enterprise-policy-needs-admin',call('alice',f'/knowledge/libraries/{kb}/vision-policy',dict(remote_allowed=True,expected_revision=0),method='PUT'),403)
    from agent.knowledge.cell_service import query_cells
    from agent.knowledge.multimodal_contracts import CellQuery
    ctx=AccessContext(user_id=run+'-alice',tenant_id='default')
    admin=AccessContext(user_id=run+'-alice',tenant_id='default',roles={'admin'})
    cat.set_acl(admin,did,[dict(subject_type='user',subject_id=ctx.user_id)])
    oldid=original['candidates'][0]['evidence_id']
    expect('old-proof-never-revives',call('alice','/knowledge/derived/'+oldid),404)
    expect('enterprise-other-user-denied',call('bob',route,dict(metric='Revenue')),404)
    refreshed=query_cells(cat,ctx,did,CellQuery(metric='Revenue'))
    assert {c['cell_id'] for c in refreshed['candidates']}=={c['cell_id'] for c in original['candidates']}
    assert {c['evidence_id'] for c in refreshed['candidates']}.isdisjoint(c['evidence_id'] for c in original['candidates'])
    checks.append(dict(name='enterprise-revocation-fresh-cell-proof-recovery',passed=True))
    expect('new-proof-readable',call('alice','/knowledge/derived/'+refreshed['candidates'][0]['evidence_id']),200)
    from agent.knowledge.m3_store import reconcile
    reconcile(cat)
    expect('new-proof-survives-reconcile',call('alice','/knowledge/derived/'+refreshed['candidates'][0]['evidence_id']),200)
    with cat.transaction() as cur:
        cur.execute('SELECT object_key,state FROM knowledge_m3_artifacts WHERE tenant_id=%s AND artifact_id=%s',('default',oldid));receipt=cur.fetchone()
    assert receipt['state']=='deleted'
    cat.objects.put_bytes(receipt['object_key'],b'{"simulated_late_write":true}','application/json')
    reconcile(cat)
    try:cat.objects.get_bytes(receipt['object_key'])
    except Exception as exc:assert getattr(exc,'code',None)=='NoSuchKey'
    else:raise AssertionError('late derived write survived reconciliation')
    checks.append(dict(name='late-derived-write-reconciled',passed=True))
finally:
    errors=[]
    for kid in owned:
        try:
            response=call('alice','/knowledge/libraries/'+kid,method='DELETE',admin=True)
            if response[0]==202:
                for jid in response[1].get('job_ids',[]):wait_job(jid)
        except Exception as exc:errors.append(type(exc).__name__)
    p=ROOT/'datasets/m3_acceptance';p.mkdir(exist_ok=True)
    (p/(run+'.json')).write_text(json.dumps(dict(checks=checks,cleanup_errors=errors),indent=2),encoding='utf-8')
print(json.dumps(dict(run_id=run,passed=len(checks))))
