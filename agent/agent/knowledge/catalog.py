"""SQL is publication authority. Object bytes and projection generations are immutable."""
import hashlib
import json
import time
from uuid import uuid4
from contextlib import contextmanager
import psycopg
from psycopg.rows import dict_row
from fastapi import HTTPException
from agent.knowledge.models import SourceRef


def digest(data):return hashlib.sha256(data).hexdigest()
def canonical(data):return json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
def now_ms():return int(time.time()*1000)


class Catalog:
    def __init__(self,dsn,objects=None):self.dsn=dsn;self.objects=objects

    @contextmanager
    def transaction(self):
        with psycopg.connect(self.dsn,row_factory=dict_row) as conn,conn.cursor() as cur:yield cur

    def principal(self,cur,ctx):
        cur.execute('SELECT active FROM users WHERE tenant_id=%s AND user_id=%s',(ctx.tenant_id,ctx.user_id))
        row=cur.fetchone()
        if not row or not row['active']:raise HTTPException(403,'identity_unavailable')

    def library(self,cur,ctx,kb_id,*,write=False):
        self.principal(cur,ctx)
        cur.execute('SELECT * FROM knowledge_bases WHERE tenant_id=%s AND kb_id=%s AND status=\'active\'',(ctx.tenant_id,kb_id))
        row=cur.fetchone()
        if not row or (row['expires_at_ms'] is not None and row['expires_at_ms']<=now_ms()):raise HTTPException(404,'source_not_found')
        if row['scope']!='enterprise' and row['owner_id']!=ctx.user_id:raise HTTPException(404,'source_not_found')
        if write and row['scope']=='enterprise' and 'admin' not in ctx.roles:raise HTTPException(403,'permission_denied')
        return row

    def create_library(self,ctx,data):
        with self.transaction() as cur:
            self.principal(cur,ctx)
            if data.source_scope=='enterprise' and 'admin' not in ctx.roles:raise HTTPException(403,'permission_denied')
            if data.source_scope=='attachment' and not now_ms()<data.expires_at_ms<=now_ms()+7*86400000:raise HTTPException(422,'invalid_attachment_expiry')
            if data.source_scope=='attachment':
                cur.execute('SELECT 1 FROM knowledge_attachment_contexts WHERE tenant_id=%s AND context_id=%s AND owner_id=%s AND expires_at_ms>=%s',(ctx.tenant_id,data.context_id,ctx.user_id,data.expires_at_ms))
                if not cur.fetchone():raise HTTPException(404,'attachment_context_not_found')
            fingerprint=digest(canonical(data.model_dump(exclude={'idempotency_key'})))
            key=(ctx.tenant_id,ctx.user_id,'create_library',data.idempotency_key)
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(':'.join(key),))
            cur.execute('SELECT * FROM knowledge_operations WHERE tenant_id=%s AND actor_id=%s AND operation=%s AND idempotency_key=%s',key)
            old=cur.fetchone()
            if old:
                if old['request_hash']!=fingerprint:raise HTTPException(409,'idempotency_conflict')
                self.library(cur,ctx,old['result']['knowledge_base_id'])
                return old['result']
            kb='kb-'+uuid4().hex
            cur.execute('INSERT INTO knowledge_bases(tenant_id,kb_id,scope,owner_id,name,context_id,expires_at_ms) VALUES(%s,%s,%s,%s,%s,%s,%s)',
                (ctx.tenant_id,kb,data.source_scope,ctx.user_id,data.name,data.context_id,data.expires_at_ms))
            result={'knowledge_base_id':kb,'source_scope':data.source_scope,'name':data.name,'revision':1}
            cur.execute('INSERT INTO knowledge_operations VALUES(%s,%s,%s,%s,%s,%s::jsonb)',(*key,fingerprint,json.dumps(result)))
            return result

    def list_libraries(self,ctx):
        with self.transaction() as cur:
            self.principal(cur,ctx)
            cur.execute("SELECT kb_id AS knowledge_base_id,name,scope AS source_scope,revision,expires_at_ms FROM knowledge_bases WHERE tenant_id=%s AND status='active' AND (scope='enterprise' OR owner_id=%s) AND (expires_at_ms IS NULL OR expires_at_ms>%s) ORDER BY created_at",(ctx.tenant_id,ctx.user_id,now_ms()))
            return cur.fetchall()

    def _document(self,cur,ctx,did,*,write=False,lock=False):
        cur.execute("SELECT * FROM knowledge_documents WHERE tenant_id=%s AND doc_id=%s AND status='active'"+(' FOR UPDATE' if lock else ''),(ctx.tenant_id,did))
        row=cur.fetchone()
        if not row:raise HTTPException(404,'source_not_found')
        kb=self.library(cur,ctx,row['kb_id'],write=write)
        if row['legacy']:
            cur.execute("SELECT d.active_version FROM documents d JOIN document_acl a USING(tenant_id,doc_id) WHERE d.tenant_id=%s AND d.doc_id=%s AND d.deleted_at IS NULL AND (a.subject_type='all' OR (a.subject_type='user' AND a.subject_id=%s) OR (a.subject_type='department' AND a.subject_id=(SELECT department_id FROM users WHERE tenant_id=%s AND user_id=%s AND active)))",(ctx.tenant_id,did,ctx.user_id,ctx.tenant_id,ctx.user_id))
            legacy=cur.fetchone()
            if not legacy:raise HTTPException(404,'source_not_found')
            if legacy['active_version']!=row['legacy_source_version']:raise HTTPException(409,'legacy_version_changed')
        elif kb['scope']=='enterprise' and not write:
            cur.execute("SELECT 1 FROM knowledge_document_acl WHERE tenant_id=%s AND doc_id=%s AND (subject_type='all' OR (subject_type='user' AND subject_id=%s) OR (subject_type='department' AND subject_id=(SELECT department_id FROM users WHERE tenant_id=%s AND user_id=%s AND active)))",(ctx.tenant_id,did,ctx.user_id,ctx.tenant_id,ctx.user_id))
            if not cur.fetchone():raise HTTPException(404,'source_not_found')
        return row,kb

    def upload(self,ctx,kb_id,content,filename,key,*,document_id=None,expected_version=None):
        from pathlib import Path
        from parsers.registry import supported_extensions
        import mimetypes
        filename=Path(filename.replace('\\','/')).name
        from agent.knowledge.parsing import enabled as parse_v2_enabled
        supported=supported_extensions()+(['.png','.jpg','.jpeg','.webp'] if parse_v2_enabled() else [])
        if not filename or Path(filename).suffix.lower() not in supported:raise HTTPException(415,'unsupported_media_type')
        if not content or len(content)>25*1024*1024:raise HTTPException(413,'file_too_large')
        suffix=Path(filename).suffix.lower()
        if suffix=='.pdf' and not content.startswith(b'%PDF'):raise HTTPException(415,'corrupt_document')
        if suffix in {'.docx','.xlsx'} and not content.startswith(b'PK'):raise HTTPException(415,'corrupt_document')
        if suffix=='.png' and not content.startswith(b'\x89PNG\r\n\x1a\n'):raise HTTPException(415,'corrupt_document')
        if suffix in {'.jpg','.jpeg'} and not content.startswith(b'\xff\xd8\xff'):raise HTTPException(415,'corrupt_document')
        if suffix=='.webp' and not (content.startswith(b'RIFF') and content[8:12]==b'WEBP'):raise HTTPException(415,'corrupt_document')
        if not key or len(key)>150:raise HTTPException(422,'idempotency_key_required')
        ch=digest(content);operation='create_version' if document_id else 'create_document'
        fingerprint=digest(canonical([kb_id,document_id,expected_version,filename,ch]))
        object_key=None
        try:
            with self.transaction() as cur:
                kb=self.library(cur,ctx,kb_id,write=True)
                opkey=(ctx.tenant_id,ctx.user_id,operation,key)
                cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(':'.join(opkey),))
                cur.execute('SELECT * FROM knowledge_operations WHERE tenant_id=%s AND actor_id=%s AND operation=%s AND idempotency_key=%s',opkey)
                old=cur.fetchone()
                if old:
                    if old['request_hash']!=fingerprint:raise HTTPException(409,'idempotency_conflict')
                    self._document(cur,ctx,old['result']['document_id'],write=True)
                    return old['result']
                cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(ctx.tenant_id+':quota:'+kb_id,))
                kb=self.library(cur,ctx,kb_id,write=True)
                cur.execute("SELECT COALESCE(sum(v.size_bytes),0) AS n FROM knowledge_versions v JOIN knowledge_documents d USING(tenant_id,doc_id) WHERE d.tenant_id=%s AND d.kb_id=%s AND v.status<>'deleted'",(ctx.tenant_id,kb_id))
                if cur.fetchone()['n']+len(content)>kb['quota_bytes']:raise HTTPException(413,'quota_exceeded')
                if document_id:
                    doc,_=self._document(cur,ctx,document_id,write=True,lock=True)
                    if doc['kb_id']!=kb_id or expected_version!=doc['active_version']:raise HTTPException(409,'version_conflict')
                    version=doc['next_version'];base=doc['active_version']
                    cur.execute('UPDATE knowledge_documents SET next_version=next_version+1 WHERE tenant_id=%s AND doc_id=%s',(ctx.tenant_id,document_id))
                else:
                    if expected_version is not None:raise HTTPException(422,'unexpected_version')
                    document_id='kd-'+uuid4().hex;version=1;base=0
                    cur.execute('INSERT INTO knowledge_documents(tenant_id,doc_id,kb_id,title,next_version) VALUES(%s,%s,%s,%s,2)',(ctx.tenant_id,document_id,kb_id,Path(filename).stem))
                    if kb['scope']=='enterprise':cur.execute("INSERT INTO knowledge_document_acl VALUES(%s,%s,'all','*')",(ctx.tenant_id,document_id))
                vid='dv-'+uuid4().hex;job='job-'+uuid4().hex
                object_key=f'knowledge/{digest(ctx.tenant_id.encode())[:16]}/{kb_id}/{vid}/source/{filename}'
                mime=mimetypes.guess_type(filename)[0] or 'application/octet-stream'
                # Independently committed intent survives rollback or an unknown
                # commit outcome. Cleanup waits before removing unreferenced bytes.
                with self.transaction() as receipt:
                    receipt.execute('INSERT INTO knowledge_object_receipts(object_key,tenant_id) VALUES(%s,%s)',(object_key,ctx.tenant_id))
                self.objects.put_bytes(object_key,content,mime)
                cur.execute('INSERT INTO knowledge_versions(tenant_id,doc_id,version,version_id,expected_version,content_hash,filename,mime_type,size_bytes,object_key,job_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(ctx.tenant_id,document_id,version,vid,base,ch,filename,mime,len(content),object_key,job))
                payload={'document_id':document_id,'version_id':vid,'user_id':ctx.user_id,'knowledge_base_id':kb_id}
                cur.execute("INSERT INTO platform_jobs(id,tenant_id,job_type,resource_id,payload,idempotency_key) VALUES(%s,%s,'knowledge_ingestion',%s,%s::jsonb,%s)",(job,ctx.tenant_id,document_id,json.dumps(payload),vid))
                cur.execute('INSERT INTO platform_outbox(job_id,tenant_id,payload) VALUES(%s,%s,%s::jsonb)',(job,ctx.tenant_id,json.dumps({'job_id':job})))
                result={'schema_version':'knowledge.upload.v1','document_id':document_id,'document_version_id':vid,'version':version,'job_id':job,'status':'queued','content_hash':ch,'duplicate_of':None}
                cur.execute('INSERT INTO knowledge_operations VALUES(%s,%s,%s,%s,%s,%s::jsonb)',(*opkey,fingerprint,json.dumps(result)))
            with self.transaction() as receipt:
                receipt.execute('DELETE FROM knowledge_object_receipts WHERE object_key=%s',(object_key,))
            return result
        except Exception:
            # Do not delete on a lost COMMIT acknowledgement: the version may
            # already be committed. The durable intent is reconciled later.
            raise

    def cleanup_orphan_objects(self):
        with self.transaction() as cur:
            cur.execute("SELECT object_key FROM knowledge_object_receipts WHERE created_at<NOW()-INTERVAL '1 hour' ORDER BY created_at LIMIT 100 FOR UPDATE SKIP LOCKED")
            for row in cur.fetchall():
                cur.execute('SELECT 1 FROM knowledge_versions WHERE object_key=%s',(row['object_key'],))
                if not cur.fetchone():self.objects.delete(row['object_key'])
                cur.execute('DELETE FROM knowledge_object_receipts WHERE object_key=%s',(row['object_key'],))

    def cleanup_unpublished_indexes(self):
        with self.transaction() as cur:
            cur.execute("""SELECT a.* FROM knowledge_index_attempts a JOIN knowledge_versions v USING(tenant_id,version_id)
                JOIN platform_jobs j ON j.id=v.job_id
                WHERE j.status IN('succeeded','failed','cancelled') AND a.created_at<NOW()-INTERVAL '1 hour'
                AND (a.manifest_id IS DISTINCT FROM v.manifest_id OR v.status IN('failed','cancelled')
                  OR (v.status='stale' AND NOT EXISTS(SELECT 1 FROM knowledge_manifest_events e WHERE e.version_id=v.version_id AND e.event='activated')))
                ORDER BY a.created_at LIMIT 10 FOR UPDATE OF j,v,a SKIP LOCKED""")
            for attempt in cur.fetchall():
                from agent.knowledge.index import cleanup
                cleanup(attempt['version_id'],attempt['collection_name'],attempt['manifest_id'])
                self.objects.delete(attempt['projection_key'])
                cur.execute('DELETE FROM knowledge_index_attempts WHERE manifest_id=%s',(attempt['manifest_id'],))

    def version(self,cur,ctx,did,vid=None):
        doc,kb=self._document(cur,ctx,did)
        cur.execute('SELECT * FROM knowledge_versions WHERE tenant_id=%s AND doc_id=%s AND '+('version_id=%s' if vid else 'version=%s'),(ctx.tenant_id,did,vid or doc['active_version']))
        version=cur.fetchone()
        if not version or version['status']=='deleted':raise HTTPException(404,'source_not_found')
        return doc,kb,version

    @staticmethod
    def ref(ctx,doc,kb,v):
        return SourceRef(tenant_id=ctx.tenant_id,knowledge_base_id=kb['kb_id'],source_scope=kb['scope'],owner_user_id=kb['owner_id'],document_id=doc['doc_id'],document_version_id=v['version_id'],version=v['version'],content_hash=v['content_hash'],projection_hash=v['projection_hash'],parse_run_id=v['parse_run_id'],manifest_id=v['manifest_id'],expires_at_ms=kb['expires_at_ms'],attachment_context_id=kb['context_id']).model_dump()

    def authorize(self,ctx,selection):
        wanted=[('enterprise',x) for x in selection.enterprise_knowledge_base_ids]+[('personal',x) for x in selection.personal_knowledge_base_ids]
        sources=[]
        with self.transaction() as cur:
            self.principal(cur,ctx)
            for did in selection.attachment_ids:
                doc,kb,v=self.version(cur,ctx,did)
                if kb['scope']!='attachment':raise HTTPException(404,'source_not_found')
                if v['status']=='active' and v['manifest_id']:sources.append(self.ref(ctx,doc,kb,v))
            if selection.mode=='enterprise_only' and not wanted:
                cur.execute("SELECT kb_id FROM knowledge_bases WHERE tenant_id=%s AND scope='enterprise' AND status='active'",(ctx.tenant_id,))
                wanted=[('enterprise',r['kb_id']) for r in cur.fetchall()]
            for scope,kid in wanted:
                kb=self.library(cur,ctx,kid)
                if kb['scope']!=scope:raise HTTPException(404,'source_not_found')
                cur.execute("SELECT doc_id FROM knowledge_documents WHERE tenant_id=%s AND kb_id=%s AND status='active' AND active_version>0",(ctx.tenant_id,kid))
                for row in cur.fetchall():
                    try:doc,kb,v=self.version(cur,ctx,row['doc_id'])
                    except HTTPException as exc:
                        if exc.status_code==404:continue
                        raise
                    if v['status']=='active' and v['manifest_id']:sources.append(self.ref(ctx,doc,kb,v))
        return sources

    def validate_sources(self,ctx,sources):
        with self.transaction() as cur:
            self.principal(cur,ctx)
            for source in sources:
                if source['tenant_id']!=ctx.tenant_id:raise HTTPException(404,'source_not_found')
                doc,kb,v=self.version(cur,ctx,source['document_id'])
                if source!=self.ref(ctx,doc,kb,v) or v['status']!='active':raise HTTPException(409,'source_changed')

    def record_artifact(self,ctx,artifact_id,sources,session_id='',kind='answer'):
        self.validate_sources(ctx,sources)
        with self.transaction() as cur:
            cur.execute('INSERT INTO knowledge_artifacts(tenant_id,artifact_id,actor_id,session_id,kind,sources) VALUES(%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING RETURNING artifact_id',(ctx.tenant_id,artifact_id,ctx.user_id,session_id or '',kind,json.dumps(sources)))
            if not cur.fetchone():
                cur.execute('SELECT actor_id,session_id,kind,sources FROM knowledge_artifacts WHERE tenant_id=%s AND artifact_id=%s',(ctx.tenant_id,artifact_id));row=cur.fetchone()
                if row!={'actor_id':ctx.user_id,'session_id':session_id or '', 'kind':kind,'sources':sources}:raise HTTPException(409,'immutable_artifact_conflict')

    def validate_artifact(self,ctx,artifact_id,*,share=False,public_read=False):
        with self.transaction() as cur:
            self.principal(cur,ctx)
            cur.execute("SELECT * FROM knowledge_artifacts WHERE tenant_id=%s AND artifact_id=%s AND (actor_id=%s OR %s) AND status='active'",(ctx.tenant_id,artifact_id,ctx.user_id,public_read))
            row=cur.fetchone()
        if not row:raise HTTPException(404,'source_unverified')
        self.validate_sources(ctx,row['sources'])
        if (share or public_read) and any(s['source_scope']!='enterprise' for s in row['sources']):raise HTTPException(403,'private_derived_content')
        return row

    def delete(self,ctx,did):
        with self.transaction() as cur:
            self.principal(cur,ctx)
            cur.execute("SELECT d.status,b.scope,b.owner_id FROM knowledge_documents d JOIN knowledge_bases b USING(tenant_id,kb_id) WHERE d.tenant_id=%s AND d.doc_id=%s FOR UPDATE OF d",(ctx.tenant_id,did))
            previous=cur.fetchone()
            if previous and previous['status']=='deleted':
                if (previous['scope']=='enterprise' and 'admin' not in ctx.roles) or (previous['scope']!='enterprise' and previous['owner_id']!=ctx.user_id):raise HTTPException(404,'source_not_found')
                return {'job_id':self.enqueue_delete(cur,ctx.tenant_id,ctx.user_id,did),'status':'deleted','document_id':did}
            doc,_=self._document(cur,ctx,did,write=True,lock=True)
            job=self.enqueue_delete(cur,ctx.tenant_id,ctx.user_id,did)
        return {'job_id':job,'status':'deleted','document_id':did}

    @staticmethod
    def enqueue_delete(cur,tenant,actor,did):
        cur.execute("UPDATE knowledge_documents SET status='deleted' WHERE tenant_id=%s AND doc_id=%s",(tenant,did))
        cur.execute("UPDATE knowledge_versions SET status='deleted' WHERE tenant_id=%s AND doc_id=%s",(tenant,did))
        cur.execute("UPDATE knowledge_artifacts SET status='stale' WHERE tenant_id=%s AND sources @> %s::jsonb",(tenant,json.dumps([{'document_id':did}])))
        cur.execute("SELECT id FROM platform_jobs WHERE tenant_id=%s AND job_type='knowledge_deletion' AND resource_id=%s",(tenant,did))
        previous=cur.fetchone()
        if previous:return previous['id']
        job='job-'+uuid4().hex
        cur.execute("INSERT INTO platform_jobs(id,tenant_id,job_type,resource_id,payload,idempotency_key) VALUES(%s,%s,'knowledge_deletion',%s,%s::jsonb,%s)",(job,tenant,did,json.dumps({'user_id':actor,'document_id':did}),did))
        cur.execute('INSERT INTO platform_outbox(job_id,tenant_id,payload) VALUES(%s,%s,%s::jsonb)',(job,tenant,json.dumps({'job_id':job})))
        return job

    def delete_library(self,ctx,kid):
        with self.transaction() as cur:
            self.principal(cur,ctx)
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(ctx.tenant_id+':quota:'+kid,))
            cur.execute('SELECT * FROM knowledge_bases WHERE tenant_id=%s AND kb_id=%s',(ctx.tenant_id,kid))
            previous=cur.fetchone()
            if previous and previous['status']=='deleted':
                if (previous['scope']=='enterprise' and 'admin' not in ctx.roles) or (previous['scope']!='enterprise' and previous['owner_id']!=ctx.user_id):raise HTTPException(404,'source_not_found')
                cur.execute("SELECT j.id FROM platform_jobs j JOIN knowledge_documents d ON j.tenant_id=d.tenant_id AND j.resource_id=d.doc_id WHERE d.tenant_id=%s AND d.kb_id=%s AND j.job_type='knowledge_deletion' ORDER BY j.id",(ctx.tenant_id,kid))
                return {'status':'deleted','job_ids':[row['id'] for row in cur.fetchall()]}
            self.library(cur,ctx,kid,write=True)
            cur.execute("UPDATE knowledge_bases SET status='deleted',revision=revision+1 WHERE tenant_id=%s AND kb_id=%s",(ctx.tenant_id,kid))
            cur.execute("SELECT doc_id FROM knowledge_documents WHERE tenant_id=%s AND kb_id=%s AND status='active' FOR UPDATE",(ctx.tenant_id,kid))
            ids=[row['doc_id'] for row in cur.fetchall()]
            jobs=[self.enqueue_delete(cur,ctx.tenant_id,ctx.user_id,did) for did in ids]
        return {'status':'deleted','job_ids':jobs}

    def expire_attachments(self):
        with self.transaction() as cur:
            cur.execute("SELECT * FROM knowledge_bases WHERE scope='attachment' AND expires_at_ms<=%s AND status='active'",(now_ms(),))
            for kb in cur.fetchall():
                cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(kb['tenant_id']+':quota:'+kb['kb_id'],))
                cur.execute("UPDATE knowledge_bases SET status='deleted',revision=revision+1 WHERE tenant_id=%s AND kb_id=%s",(kb['tenant_id'],kb['kb_id']))
                cur.execute("SELECT doc_id FROM knowledge_documents WHERE tenant_id=%s AND kb_id=%s AND status='active'",(kb['tenant_id'],kb['kb_id']))
                for row in cur.fetchall():self.enqueue_delete(cur,kb['tenant_id'],kb['owner_id'],row['doc_id'])

    def set_acl(self,ctx,did,entries):
        with self.transaction() as cur:
            doc,kb=self._document(cur,ctx,did,write=True,lock=True)
            if kb['scope']!='enterprise':raise HTTPException(403,'private_owner_cannot_be_shared')
            table='document_acl' if doc['legacy'] else 'knowledge_document_acl'
            cur.execute(f'DELETE FROM {table} WHERE tenant_id=%s AND doc_id=%s',(ctx.tenant_id,did))
            for entry in entries:
                cur.execute(f'INSERT INTO {table}(tenant_id,doc_id,subject_type,subject_id) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',(ctx.tenant_id,did,entry['subject_type'],entry['subject_id']))
            cur.execute("UPDATE knowledge_artifacts SET status='stale' WHERE tenant_id=%s AND sources @> %s::jsonb",(ctx.tenant_id,json.dumps([{'document_id':did}])))
        return {'status':'updated'}
