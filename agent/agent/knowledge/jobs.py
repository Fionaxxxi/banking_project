import json
import os
import tempfile
from pathlib import Path
from uuid import uuid4
from agent.knowledge.catalog import Catalog,canonical,digest
from agent.authz.models import AccessContext


def ingest(job,dsn):
    from storage.object_store import get_object_store
    from parsers.registry import parse_file
    from pipeline.chunker import chunk_from_blocks,chunk_text
    from pipeline.embedder import embed_texts
    from agent.knowledge import index
    objects=get_object_store();catalog=Catalog(dsn,objects)
    ctx=AccessContext(user_id=job.payload['user_id'],tenant_id=job.tenant_id)
    did=job.payload['document_id'];vid=job.payload['version_id']
    source=None
    try:
        with catalog.transaction() as cur:
            doc,kb,v=catalog.version(cur,ctx,did,vid)
            if v['status']=='active':return {'document_id':did,'version':v['version'],'status':'active'}
            if v['status'] in {'deleted','stale','cancelled'}:return {'status':v['status']}
            cur.execute("UPDATE knowledge_versions SET status='parsing' WHERE version_id=%s",(vid,))
        content=objects.get_bytes(v['object_key'])
        if digest(content)!=v['content_hash']:raise ValueError('content_hash_mismatch')
        with tempfile.TemporaryDirectory(prefix='knowledge-parse-') as directory:
            path=Path(directory)/('source'+Path(v['filename']).suffix);path.write_bytes(content)
            from agent.knowledge import parsing as quality
            if quality.enabled():
                parsed,result=quality.prepare(catalog,ctx,job,did,vid,v,path,Path(directory)/'previews')
                if result.acceptance!='accepted':
                    return {'status':'needs_review','document_id':did,'document_version_id':vid,'parse_run_id':result.parse_run_id}
            else:
                parsed=parse_file(str(path));parsed=parsed[0] if isinstance(parsed,list) else parsed
        parsed.doc_id=did;parsed.title=Path(v['filename']).stem
        if not quality.enabled():
            parsed.chunks=chunk_from_blocks(parsed.content_blocks,vid,chunk_size=500,overlap=100) if parsed.content_blocks else chunk_text(parsed.content,vid,chunk_size=500,overlap=100)
        if not parsed.chunks:raise ValueError('no_extractable_content')
        projection=parsed.model_dump(mode='json');projection['doc_id']=did
        projection['source_url']=f'/api/knowledge/documents/{did}/versions/{vid}/source'
        projection['parse_run_id']=parsed.metadata.get('parse_run_id') or 'parse-'+uuid4().hex
        data=canonical(projection);ph=digest(data);pkey=v['object_key'].rsplit('/source/',1)[0]+'/projection/'+ph+'.json'
        source={'version_id':vid,'tenant_id':job.tenant_id,'knowledge_base_id':kb['kb_id'],'owner_user_id':kb['owner_id'],
                'source_scope':kb['scope'],'document_version_id':vid,'document_id':did,'manifest_id':'manifest-'+uuid4().hex}
        with catalog.transaction() as cur:
            cur.execute('INSERT INTO knowledge_index_attempts(tenant_id,version_id,manifest_id,collection_name,projection_key) VALUES(%s,%s,%s,%s,%s)',
                (job.tenant_id,vid,source['manifest_id'],'kv_'+digest((vid+source['manifest_id']).encode())[:40],pkey))
        objects.put_bytes(pkey,data,'application/json')
        vectors=embed_texts([c['text'] for c in projection['chunks']])
        collection,dimension=index.build(source,projection,vectors)
        published=publish(catalog,ctx,job,did,vid,v,source,pkey,ph,projection,collection,dimension)
        if quality.enabled() and published['status']=='active':
            with catalog.transaction() as cur:
                cur.execute("UPDATE knowledge_parse_runs SET status='published' WHERE tenant_id=%s AND version_id=%s AND run_id=%s AND status='accepted'",(ctx.tenant_id,vid,projection['parse_run_id']))
        return published
    except Exception as exc:
        with catalog.transaction() as cur:
            cur.execute("UPDATE knowledge_versions SET status='failed',error_code=%s WHERE version_id=%s AND status NOT IN('active','deleted','stale') AND EXISTS(SELECT 1 FROM platform_jobs WHERE id=%s AND worker_id=%s AND version=%s AND status='running' AND NOT cancel_requested)",
                (getattr(exc,'code',type(exc).__name__),vid,job.id,job.worker_id,job.version))
        if source:
            # The receipt is retained if cleanup fails, so deletion can retry it.
            index.cleanup(vid,'kv_'+digest((vid+source['manifest_id']).encode())[:40],source['manifest_id'])
            objects.delete(pkey)
        raise


def delete(job,dsn):
    from storage.object_store import get_object_store
    from agent.knowledge.index import cleanup
    objects=get_object_store();catalog=Catalog(dsn,objects)
    with catalog.transaction() as cur:
        cur.execute("SELECT 1 FROM knowledge_documents WHERE tenant_id=%s AND doc_id=%s AND status='deleted'",(job.tenant_id,job.resource_id))
        if not cur.fetchone():raise ValueError('tombstone_required')
        cur.execute('SELECT * FROM knowledge_versions WHERE tenant_id=%s AND doc_id=%s',(job.tenant_id,job.resource_id));versions=cur.fetchall()
    for version in versions:
        from agent.knowledge.parsing import cleanup as cleanup_parse
        cleanup_parse(catalog,job.tenant_id,version['version_id'])
        from agent.knowledge.m3_store import cleanup as cleanup_m3
        cleanup_m3(catalog,job.tenant_id,version['version_id'])
        from agent.knowledge.wiki_service import cleanup as cleanup_wiki
        cleanup_wiki(catalog,job.tenant_id,version['version_id'])
        from agent.knowledge.memory_v5 import cleanup as cleanup_memory
        cleanup_memory(catalog,job.tenant_id,version['version_id'])
        if version['collection_name']=='doc_chunks':
            from storage.document_store import delete_document
            from storage.milvus_store import MilvusStore
            from retrieval.bm25_index import BM25Index
            # Serialize updates to the shared legacy lexical projection.
            with catalog.transaction() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtext('legacy-lexical-publication'))")
                MilvusStore(host=os.getenv('MILVUS_HOST','localhost'),port=os.getenv('MILVUS_PORT','19530')).delete_by_doc_ids([job.resource_id])
                delete_document(job.resource_id)
                lexical=BM25Index();lexical.build_from_documents();lexical.save(BM25Index.default_index_path())
                cur.execute("UPDATE documents SET status='deleted',deleted_at=NOW(),updated_at=NOW() WHERE tenant_id=%s AND doc_id=%s",(job.tenant_id,job.resource_id))
        cleanup(version['version_id'],version['collection_name'] if str(version['collection_name']).startswith('kv_') else None)
        for key in (version['object_key'],version['projection_key']):
            if key:objects.delete(key)
        with catalog.transaction() as cur:
            cur.execute('SELECT * FROM knowledge_index_attempts WHERE tenant_id=%s AND version_id=%s',(job.tenant_id,version['version_id']));attempts=cur.fetchall()
        for attempt in attempts:
            cleanup(version['version_id'],attempt['collection_name'])
            objects.delete(attempt['projection_key'])
    return {'deleted':True,'document_id':job.resource_id,'versions_cleaned':len(versions)}


def publish(catalog,ctx,job,did,vid,v,source,pkey,ph,projection,collection,dimension):
    with catalog.transaction() as cur:
        doc,kb=catalog._document(cur,ctx,did,lock=True)
        # A retried or cancelled lease cannot publish an older execution.
        cur.execute('SELECT * FROM platform_jobs WHERE id=%s FOR UPDATE',(job.id,));lease=cur.fetchone()
        if not lease or lease['worker_id']!=job.worker_id or lease['version']!=job.version or lease['cancel_requested'] or lease['status']!='running':raise ValueError('stale_worker_fence')
        cur.execute("UPDATE knowledge_versions SET projection_key=%s,projection_hash=%s,parse_run_id=%s,collection_name=%s,dimension=%s,embedding_model=%s,embedding_fingerprint=%s,manifest_id=%s,chunk_count=%s,status='ready' WHERE version_id=%s AND status<>'deleted'",
            (pkey,ph,projection['parse_run_id'],collection,dimension,os.getenv('LOCAL_EMBEDDING_MODEL_PATH',''),source['embedding_fingerprint'],source['manifest_id'],len(projection['chunks']),vid))
        if doc['active_version']!=v['expected_version']:
            cur.execute("UPDATE knowledge_versions SET status='stale' WHERE version_id=%s",(vid,))
            return {'status':'stale','document_id':did}
        cur.execute("UPDATE knowledge_versions SET status='stale' WHERE tenant_id=%s AND doc_id=%s AND status='active'",(job.tenant_id,did))
        cur.execute("UPDATE knowledge_versions SET status='active' WHERE version_id=%s",(vid,))
        cur.execute('UPDATE knowledge_documents SET active_version=%s WHERE tenant_id=%s AND doc_id=%s',(v['version'],job.tenant_id,did))
        cur.execute("UPDATE knowledge_artifacts SET status='stale' WHERE tenant_id=%s AND sources @> %s::jsonb",(job.tenant_id,json.dumps([{'document_id':did}])))
        cur.execute("INSERT INTO knowledge_manifest_events(tenant_id,doc_id,version_id,event) VALUES(%s,%s,%s,'activated')",(job.tenant_id,did,vid))
    return {'status':'active','document_id':did,'version':v['version'],'document_version_id':vid,'chunk_count':len(projection['chunks'])}
