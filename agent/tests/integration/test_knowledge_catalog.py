"""M1 catalogue semantics on actual isolated PostgreSQL, without model calls."""
import os,json
from pathlib import Path
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import pytest
import psycopg
from psycopg.conninfo import make_conninfo
from fastapi import HTTPException
from agent.authz.models import AccessContext
from agent.knowledge.catalog import Catalog
from agent.knowledge.models import LibraryCreate,SourceSelection


class Objects:
    def __init__(self):self.data={};self.puts=0
    def put_bytes(self,key,value,mime):self.data[key]=value;self.puts+=1
    def delete(self,key):self.data.pop(key,None)


@pytest.fixture
def setup():
    dsn=os.environ['M1_TEST_DSN'];schema='m1_'+uuid4().hex
    with psycopg.connect(dsn,autocommit=True) as conn:conn.execute(f'CREATE SCHEMA {schema}')
    scoped=make_conninfo(dsn,options='-c search_path='+schema)
    root=Path(__file__).resolve().parents[3]
    with psycopg.connect(scoped) as conn:
        for file in ('001_research.sql','002_platform.sql','003_knowledge.sql'):
            conn.execute((root/'deploy/postgres'/file).read_text(encoding='utf8'))
        for tenant,user in [('t1','alice'),('t1','bob'),('t1','admin'),('t2','alice')]:
            conn.execute('INSERT INTO users(tenant_id,user_id,name) VALUES(%s,%s,%s)',(tenant,user,user))
    objects=Objects();cat=Catalog(scoped,objects)
    alice=AccessContext(user_id='alice',tenant_id='t1');bob=AccessContext(user_id='bob',tenant_id='t1')
    try:yield cat,alice,bob,objects
    finally:
        with psycopg.connect(dsn,autocommit=True) as conn:conn.execute(f'DROP SCHEMA {schema} CASCADE')


def library(cat,ctx,key='create'):
    return cat.create_library(ctx,LibraryCreate(name='Financial documents',idempotency_key=key))['knowledge_base_id']


def denied(call,status=404):
    with pytest.raises(HTTPException) as error:call()
    assert error.value.status_code==status


def test_private_owner_tenant_and_admin_are_distinct(setup):
    cat,alice,bob,_=setup;kid=library(cat,alice)
    for ctx in (bob,AccessContext(user_id='admin',tenant_id='t1',roles={'admin'}),AccessContext(user_id='alice',tenant_id='t2')):
        denied(lambda:cat.authorize(ctx,SourceSelection(mode='personal_only',personal_knowledge_base_ids=[kid])))


def test_library_idempotency_binds_actor_and_request_digest(setup):
    cat,alice,bob,_=setup;first=library(cat,alice)
    assert library(cat,alice)==first
    assert library(cat,bob)!=first
    denied(lambda:cat.create_library(alice,LibraryCreate(name='Different',idempotency_key='create')),409)


def test_upload_retry_is_not_a_second_job_and_different_bytes_conflict(setup):
    cat,alice,bob,objects=setup;kid=library(cat,alice)
    result=cat.upload(alice,kid,b'# Revenue\n2025 revenue 1234 CNY','report.md','upload')
    assert cat.upload(alice,kid,b'# Revenue\n2025 revenue 1234 CNY','report.md','upload')==result
    assert objects.puts==1
    denied(lambda:cat.upload(alice,kid,b'# Other','report.md','upload'),409)
    other=cat.upload(bob,library(cat,bob),b'# Revenue\n2025 revenue 1234 CNY','report.md','upload')
    assert result['content_hash']==other['content_hash'] and result['document_id']!=other['document_id']
    assert other['duplicate_of'] is None


def test_pending_or_failed_candidate_does_not_change_active_version(setup):
    cat,alice,_,_=setup;kid=library(cat,alice)
    first=cat.upload(alice,kid,b'# First','report.md','first')
    with cat.transaction() as cur:
        cur.execute('UPDATE knowledge_documents SET active_version=1 WHERE doc_id=%s',(first['document_id'],))
        cur.execute("UPDATE knowledge_versions SET status='active' WHERE version_id=%s",(first['document_version_id'],))
    second=cat.upload(alice,kid,b'# Bad candidate','report.md','second',document_id=first['document_id'],expected_version=1)
    with cat.transaction() as cur:
        cur.execute("UPDATE knowledge_versions SET status='failed' WHERE version_id=%s",(second['document_version_id'],))
        doc,_,_=cat.version(cur,alice,first['document_id'])
        assert doc['active_version']==1
    denied(lambda:cat.upload(alice,kid,b'# Third','report.md','third',document_id=first['document_id'],expected_version=0),409)


def test_concurrent_uploads_have_distinct_immutable_version_ids(setup):
    cat,alice,_,_=setup;kid=library(cat,alice)
    first=cat.upload(alice,kid,b'# First','report.md','first')
    with cat.transaction() as cur:cur.execute('UPDATE knowledge_documents SET active_version=1 WHERE doc_id=%s',(first['document_id'],))
    def upload(n):return cat.upload(alice,kid,f'# Candidate {n}'.encode(),'report.md',f'candidate-{n}',document_id=first['document_id'],expected_version=1)
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(upload,(1,2)))
    assert {r['version'] for r in results}=={2,3}
    assert len({r['document_version_id'] for r in results})==2


def test_disabled_and_unknown_principals_are_denied(setup):
    cat,alice,_,_=setup;kid=library(cat,alice)
    denied(lambda:cat.list_libraries(AccessContext(user_id='unknown',tenant_id='t1')),403)
    with cat.transaction() as cur:cur.execute("UPDATE users SET active=FALSE WHERE tenant_id='t1' AND user_id='alice'")
    denied(lambda:cat.list_libraries(alice),403)


def test_attachment_cannot_bind_another_owners_draft(setup):
    cat,alice,bob,_=setup
    with cat.transaction() as cur:cur.execute("INSERT INTO knowledge_attachment_contexts VALUES('t1','draft-bob','bob',9999999999999)")
    from agent.knowledge.catalog import now_ms
    denied(lambda:cat.create_library(alice,LibraryCreate(name='Attachment',source_scope='attachment',context_id='draft-bob',expires_at_ms=now_ms()+60000,idempotency_key='att')))


def test_new_private_request_does_not_silently_select_enterprise(setup):
    cat,alice,_,_=setup;kid=library(cat,alice)
    assert cat.authorize(alice,SourceSelection(mode='personal_only',personal_knowledge_base_ids=[kid]))==[]
    denied(lambda:cat.authorize(alice,SourceSelection(mode='personal_only',personal_knowledge_base_ids=['unknown-kb'])))


def test_logical_delete_precedes_cleanup_and_is_owner_checked(setup):
    cat,alice,bob,objects=setup;kid=library(cat,alice)
    doc=cat.upload(alice,kid,b'# Financial fact','report.md','upload')
    denied(lambda:cat.delete(bob,doc['document_id']))
    result=cat.delete(alice,doc['document_id']);assert result['status']=='deleted'
    assert cat.delete(alice,doc['document_id'])==result
    assert objects.data,'Cleanup is asynchronous; SQL tombstone must already deny access'
    with cat.transaction() as cur:denied(lambda:cat.version(cur,alice,doc['document_id'],doc['document_version_id']))


def candidate(cat,ctx,kid,content=b'# Test',key='upload',did=None,expected=None):
    result=cat.upload(ctx,kid,content,'report.md',key,document_id=did,expected_version=expected)
    from agent.jobs.store import PostgresJobStore
    job=PostgresJobStore(cat.dsn).start(result['job_id'],'worker-'+key)
    with cat.transaction() as cur:doc,kb,v=cat.version(cur,ctx,result['document_id'],result['document_version_id'])
    metadata={'manifest_id':'manifest-'+uuid4().hex,'embedding_fingerprint':'f'*64}
    args=(cat,ctx,job,result['document_id'],result['document_version_id'],v,metadata,'projection-key','a'*64,{'parse_run_id':'parse-test','chunks':[{'text':'fact'}]},'kv_test',384)
    return result,job,args


def test_publication_rejects_stolen_worker_lease(setup):
    from agent.knowledge.jobs import publish
    from agent.jobs.store import PostgresJobStore
    cat,alice,_,_=setup;kid=library(cat,alice)
    result,old,args=candidate(cat,alice,kid)
    assert PostgresJobStore(cat.dsn).start(old.id,'new-worker') is None
    with cat.transaction() as cur:
        cur.execute("UPDATE platform_jobs SET updated_at=NOW()-INTERVAL '6 minutes' WHERE id=%s",(old.id,))
    PostgresJobStore(cat.dsn).start(old.id,'new-worker')
    with pytest.raises(ValueError,match='stale_worker_fence'):publish(*args)
    with cat.transaction() as cur:
        cur.execute('SELECT active_version FROM knowledge_documents WHERE doc_id=%s',(result['document_id'],));assert cur.fetchone()['active_version']==0


def test_publication_rejects_cancelled_job(setup):
    from agent.knowledge.jobs import publish
    from agent.jobs.store import PostgresJobStore
    cat,alice,_,_=setup;result,job,args=candidate(cat,alice,library(cat,alice))
    PostgresJobStore(cat.dsn).request_cancel(job.id,alice.tenant_id)
    with pytest.raises(ValueError,match='stale_worker_fence'):publish(*args)


def test_concurrent_candidate_activation_is_compare_and_swap(setup):
    from agent.knowledge.jobs import publish
    cat,alice,_,_=setup;kid=library(cat,alice)
    first,_,args=candidate(cat,alice,kid);assert publish(*args)['status']=='active'
    left=candidate(cat,alice,kid,b'# Second','second',first['document_id'],1)
    right=candidate(cat,alice,kid,b'# Third','third',first['document_id'],1)
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda item:publish(*item[2]),(left,right)))
    assert sorted(r['status'] for r in results)==['active','stale']
    with cat.transaction() as cur:
        cur.execute("SELECT count(*) AS n FROM knowledge_versions WHERE doc_id=%s AND status='active'",(first['document_id'],));assert cur.fetchone()['n']==1


def test_lineage_cannot_change_tenant_or_digest_and_private_cannot_be_shared(setup):
    from agent.knowledge.jobs import publish
    cat,alice,_,_=setup;result,_,args=candidate(cat,alice,library(cat,alice));publish(*args)
    with cat.transaction() as cur:doc,kb,v=cat.version(cur,alice,result['document_id']);source=cat.ref(alice,doc,kb,v)
    cat.record_artifact(alice,'answer-1',[source],'session')
    denied(lambda:cat.validate_artifact(alice,'answer-1',share=True),403)
    denied(lambda:cat.record_artifact(alice,'answer-2',[{**source,'tenant_id':'t2'}]),404)
    denied(lambda:cat.record_artifact(alice,'answer-3',[{**source,'projection_hash':'b'*64}]),409)
    cat.delete(alice,result['document_id'])
    denied(lambda:cat.validate_artifact(alice,'answer-1'))


def test_enterprise_acl_revoke_is_checked_on_every_artifact_read(setup):
    from agent.knowledge.jobs import publish
    cat,alice,_,_=setup;admin=AccessContext(user_id='admin',tenant_id='t1',roles={'admin'})
    kid=cat.create_library(admin,LibraryCreate(name='Enterprise',source_scope='enterprise',idempotency_key='public'))['knowledge_base_id']
    result,_,args=candidate(cat,admin,kid);publish(*args)
    with cat.transaction() as cur:doc,kb,v=cat.version(cur,alice,result['document_id']);source=cat.ref(alice,doc,kb,v)
    cat.record_artifact(alice,'public-answer',[source])
    with cat.transaction() as cur:cur.execute('DELETE FROM knowledge_document_acl WHERE doc_id=%s',(result['document_id'],))
    denied(lambda:cat.validate_artifact(alice,'public-answer'))


def test_delete_entire_library_tombstones_all_versions_in_one_transaction(setup):
    cat,alice,_,_=setup;kid=library(cat,alice)
    left=cat.upload(alice,kid,b'# One','one.md','one');right=cat.upload(alice,kid,b'# Two','two.md','two')
    result=cat.delete_library(alice,kid);assert len(result['job_ids'])==2
    with cat.transaction() as cur:
        for did in (left['document_id'],right['document_id']):
            cur.execute('SELECT status FROM knowledge_documents WHERE doc_id=%s',(did,));assert cur.fetchone()['status']=='deleted'


def test_stale_worker_cannot_finish_or_requeue_current_job(setup):
    from agent.jobs.store import PostgresJobStore,JobVersionConflict
    cat,alice,_,_=setup;_,job,_=candidate(cat,alice,library(cat,alice))
    store=PostgresJobStore(cat.dsn)
    store.request_cancel(job.id,alice.tenant_id)
    with pytest.raises(JobVersionConflict):store.finish(job.id,{},expected_version=job.version,worker_id=job.worker_id)
    with pytest.raises(JobVersionConflict):store.fail(job.id,'application','late',retry=True,expected_version=job.version,worker_id=job.worker_id)


def test_attachment_expiry_revokes_read_and_enqueues_cleanup(setup):
    from agent.knowledge.catalog import now_ms
    cat,alice,_,_=setup
    with cat.transaction() as cur:cur.execute("INSERT INTO knowledge_attachment_contexts VALUES('t1','own-draft','alice',%s)",(now_ms()+60000,))
    kid=cat.create_library(alice,LibraryCreate(name='Attachment',source_scope='attachment',context_id='own-draft',expires_at_ms=now_ms()+30000,idempotency_key='att'))['knowledge_base_id']
    upload=cat.upload(alice,kid,b'# Test','test.md','upload')
    with cat.transaction() as cur:cur.execute('UPDATE knowledge_bases SET expires_at_ms=%s WHERE kb_id=%s',(now_ms()-1,kid))
    with cat.transaction() as cur:denied(lambda:cat.version(cur,alice,upload['document_id']))
    cat.expire_attachments()
    with cat.transaction() as cur:
        cur.execute('SELECT status FROM knowledge_documents WHERE doc_id=%s',(upload['document_id'],));assert cur.fetchone()['status']=='deleted'


def test_sqlite_identity_does_not_cross_tenants_or_allow_disabled_admin(tmp_path):
    from agent.authz.store import PermissionStore
    store=PermissionStore(str(tmp_path/'permissions.db'))
    store.upsert_user('same','First',tenant_id='t1')
    store.set_document_acl('doc','t2','Other tenant','all')
    assert store.allowed_doc_ids_fail_closed('same','t2',tenant_admin=True)==set()
    store.upsert_user('same','Second',tenant_id='t2',active=False)
    assert not store.can_access_document('same','t2','doc',tenant_admin=True)
    store.upsert_user('same','Second',tenant_id='t2',active=True)
    assert store.allowed_doc_ids_fail_closed('same','t2')=={'doc'}


def test_failed_upload_retains_durable_receipt_then_reaps_unreferenced_object(setup):
    cat,alice,_,objects=setup;kid=library(cat,alice)
    original=objects.put_bytes
    def interrupted(key,value,mime):
        original(key,value,mime)
        raise RuntimeError('lost object acknowledgement')
    objects.put_bytes=interrupted
    with pytest.raises(RuntimeError):cat.upload(alice,kid,b'# Test','test.md','interrupted')
    assert objects.data
    with cat.transaction() as cur:
        cur.execute("UPDATE knowledge_object_receipts SET created_at=NOW()-INTERVAL '2 hours'")
        cur.execute('SELECT count(*) AS n FROM knowledge_versions');assert cur.fetchone()['n']==0
    cat.cleanup_orphan_objects()
    assert not objects.data


def test_reconciliation_never_deletes_a_committed_original(setup):
    cat,alice,_,objects=setup;kid=library(cat,alice)
    uploaded=cat.upload(alice,kid,b'# Original','test.md','uploaded')
    with cat.transaction() as cur:
        cur.execute('SELECT object_key FROM knowledge_versions WHERE version_id=%s',(uploaded['document_version_id'],));key=cur.fetchone()['object_key']
        cur.execute("INSERT INTO knowledge_object_receipts VALUES(%s,'t1',NOW()-INTERVAL '2 hours')",(key,))
    cat.cleanup_orphan_objects()
    assert key in objects.data


def test_dead_worker_recovery_fences_old_execution_and_renews_new_lease(setup):
    from agent.jobs.store import PostgresJobStore,JobVersionConflict
    cat,alice,_,_=setup;_,old,_=candidate(cat,alice,library(cat,alice));store=PostgresJobStore(cat.dsn)
    with cat.transaction() as cur:cur.execute("UPDATE platform_jobs SET updated_at=NOW()-INTERVAL '6 minutes' WHERE id=%s",(old.id,))
    store.recover_stale_jobs()
    new=store.start(old.id,'replacement-worker')
    assert new is not None and new.version>old.version
    assert store.renew_lease(new.id,new.worker_id,new.version)
    assert not store.renew_lease(old.id,old.worker_id,old.version)
    with pytest.raises(JobVersionConflict):store.finish(old.id,{},expected_version=old.version,worker_id=old.worker_id)


def test_cancelled_queued_job_reaches_terminal_status(setup):
    from agent.jobs.store import PostgresJobStore
    cat,alice,_,_=setup;uploaded=cat.upload(alice,library(cat,alice),b'# Test','test.md','upload');store=PostgresJobStore(cat.dsn)
    store.request_cancel(uploaded['job_id'],alice.tenant_id);store.recover_stale_jobs()
    with cat.transaction() as cur:
        cur.execute('SELECT status FROM platform_jobs WHERE id=%s',(uploaded['job_id'],));assert cur.fetchone()['status']=='cancelled'
        cur.execute('SELECT status FROM knowledge_versions WHERE version_id=%s',(uploaded['document_version_id'],));assert cur.fetchone()['status']=='cancelled'


def test_orphan_index_reconciliation_preserves_published_generation(setup,monkeypatch):
    from agent.knowledge.jobs import publish
    from agent.jobs.store import PostgresJobStore
    cat,alice,_,objects=setup;uploaded,job,args=candidate(cat,alice,library(cat,alice));publish(*args)
    PostgresJobStore(cat.dsn).finish(job.id,{},expected_version=job.version,worker_id=job.worker_id)
    with cat.transaction() as cur:
        for manifest,key in [(args[6]['manifest_id'],'published'),('old-attempt','orphan')]:
            objects.data[key]=b'projection'
            cur.execute("INSERT INTO knowledge_index_attempts VALUES('t1',%s,%s,'kv_test',%s,NOW()-INTERVAL '2 hours')",(uploaded['document_version_id'],manifest,key))
    cleaned=[]
    monkeypatch.setattr('agent.knowledge.index.cleanup',lambda vid,name,manifest='':cleaned.append(manifest))
    cat.cleanup_unpublished_indexes()
    assert cleaned==['old-attempt']
    assert 'published' in objects.data and 'orphan' not in objects.data
