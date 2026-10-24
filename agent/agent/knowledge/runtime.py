import os
import json
import time
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4
from pathlib import Path
from functools import lru_cache
from fastapi import HTTPException
from agent.authz.context import current_access_context
from agent.knowledge.catalog import Catalog,digest
from agent.knowledge.models import SourceSelection,SourceRef,Dependency,AuthorizedManifest

current_manifest=ContextVar('authorized_knowledge_manifest',default=None)


def enabled():return any(os.getenv(key,'false').lower()=='true' for key in ('KNOWLEDGE_V2_ENABLED','KNOWLEDGE_CATALOG_REQUIRED'))


def catalog():
    from storage.object_store import get_object_store
    return Catalog(os.environ['DATABASE_URL'],get_object_store())


def check():
    manifest=current_manifest.get()
    if manifest is not None:
        if time.time()*1000>=manifest['expires_at_ms']:raise HTTPException(409,'source_manifest_expired')
        catalog().validate_sources(current_access_context.get(),manifest['sources'])
        for source in manifest['sources']:
            if source['manifest_id'].startswith('legacy-'):verify_legacy_projection(source['document_id'],source['projection_hash'])


@lru_cache(maxsize=64)
def _projection_hash(path,modified,size):
    from toolset.tool_layer.search_tool import _read_source_projection
    from agent.knowledge.catalog import canonical
    return digest(canonical(_read_source_projection(path,modified,size)))


def verify_legacy_projection(did,expected):
    from storage.document_store import DOCS_DIR
    root=Path(DOCS_DIR).resolve();path=(root/(did+'.json')).resolve()
    if root not in path.parents:raise HTTPException(409,'invalid_legacy_projection')
    try:
        stat=path.stat();actual=_projection_hash(str(path),stat.st_mtime_ns,stat.st_size)
    except OSError:raise HTTPException(409,'legacy_projection_unavailable')
    if actual!=expected:raise HTTPException(409,'legacy_projection_changed')


def warm_legacy_projections():
    if not enabled():return
    with catalog().transaction() as cur:
        cur.execute("SELECT v.doc_id,v.projection_hash FROM knowledge_versions v JOIN knowledge_documents d USING(tenant_id,doc_id) WHERE d.legacy AND d.status='active' AND v.status='active'")
        for row in cur.fetchall():verify_legacy_projection(row['doc_id'],row['projection_hash'])


@contextmanager
def request_scope(request):
    selection=getattr(request,'source_selection',None)
    if not enabled():
        if selection is not None:raise HTTPException(503,'knowledge_v2_unavailable')
        yield
        return
    if getattr(request,'mode','chat')!='chat' and selection is not None:raise HTTPException(409,'private_research_not_enabled')
    sources=catalog().authorize(current_access_context.get(),selection or SourceSelection())
    if not sources:raise HTTPException(409,'no_authorized_sources')
    expires=int(time.time()*1000)+300000
    expires=min([expires]+[s['expires_at_ms'] for s in sources if s['expires_at_ms'] is not None])
    token=current_manifest.set({'schema_version':'knowledge.authorized_manifest.v1','manifest_id':'request-'+uuid4().hex,
        'actor_user_id':current_access_context.get().user_id,'tenant_id':current_access_context.get().tenant_id,
        'sources':sources,'expires_at_ms':expires})
    try:
        check();yield
        check()
    finally:current_manifest.reset(token)


def history_allowed(session_id):
    manifest=current_manifest.get()
    if manifest is None:return True
    ctx=current_access_context.get()
    with catalog().transaction() as cur:
        cur.execute('SELECT sources,status FROM knowledge_artifacts WHERE tenant_id=%s AND actor_id=%s AND session_id=%s',(ctx.tenant_id,ctx.user_id,session_id or ''))
        rows=cur.fetchall()
    if not rows:return False
    selected={s['document_version_id'] for s in manifest['sources']}
    for row in rows:
        if row['status']!='active' or not {s['document_version_id'] for s in row['sources']}<=selected:return False
        try:catalog().validate_sources(ctx,row['sources'])
        except HTTPException:return False
    return True


def record_response(response,session_id):
    manifest=current_manifest.get()
    if manifest is None:return
    check()
    sources={s['document_id']:s for s in manifest['sources']}
    used=[]
    for position,cite in enumerate(response.citations):
        source=sources.get(cite.doc_id)
        if source is None:raise HTTPException(409,'unverified_evidence')
        cite.schema_version='knowledge.evidence.v2';cite.source=SourceRef.model_validate(source)
        cite.evidence_id=digest((source['document_version_id']+':'+source['projection_hash']+':'+cite.chunk_id).encode())
        cite.dependency=Dependency(artifact_id=response.trace_id,sources=[SourceRef.model_validate(source)])
        cite.source_url=f"/api/knowledge/documents/{source['document_id']}/versions/{source['document_version_id']}/source"
        from agent.schemas.chat import CitationV2
        response.citations[position]=CitationV2.model_validate(cite.model_dump())
        if source not in used:used.append(source)
    if used:
        catalog().record_artifact(current_access_context.get(),response.trace_id,used,session_id or '')
        response.source_manifest=AuthorizedManifest.model_validate({**manifest,'sources':used})
    elif response.status in {'success','clarification_required'} and manifest['sources']:
        catalog().record_artifact(current_access_context.get(),response.trace_id,manifest['sources'],session_id or '',kind='scope_context')
        response.source_manifest=AuthorizedManifest.model_validate(manifest)


def legacy_search_filters(tool,query,filters,authorized_ids):
    """Retain explicit source inference without allowing it to expand the ACL."""
    effective=dict(filters or {})
    effective.pop('doc_id',None);effective.pop('doc_ids',None)
    inferred=tool._apply_explicit_source_scope(query,effective)
    named=inferred.get('doc_ids') or inferred.get('doc_id')
    named={named} if isinstance(named,str) else set(named or authorized_ids)
    effective['doc_ids']=[identity for identity in authorized_ids if identity in named]
    return effective


def scoped_search(tool,query,top_k,mode,filters=None):
    manifest=current_manifest.get()
    if manifest is None:return None
    check();ctx=current_access_context.get();rows=[];legacy=[]
    requested=(filters or {}).get('doc_ids',(filters or {}).get('doc_id'))
    requested={requested} if isinstance(requested,str) else set(requested) if requested is not None else None
    for source in manifest['sources']:
        if requested is not None and source['document_id'] not in requested:continue
        with catalog().transaction() as cur:doc,kb,v=catalog().version(cur,ctx,source['document_id'])
        if v['collection_name']=='doc_chunks':
            legacy.append(source['document_id']);continue
        data=catalog().objects.get_bytes(v['projection_key'])
        if digest(data)!=v['projection_hash']:raise HTTPException(409,'projection_hash_mismatch')
        projection=json.loads(data)
        from agent.knowledge.index import search
        for chunk in search(source,v,projection,query,mode,top_k):
            rows.append({'doc_id':doc['doc_id'],'chunk_id':chunk['chunk_id'],'chunk_index':chunk['index'],
                'title':doc['title'],'chunk_text':chunk['text'],'source_url':projection['source_url'],
                'score':chunk['score'],'page_start':chunk.get('page_start'),'page_end':chunk.get('page_end'),
                'cell_range':chunk.get('cell_range',''),'table_id':chunk.get('table_id',''),'source':source,
                'source_regions':chunk.get('metadata',{}).get('source_regions',[]),
                'location_status':chunk.get('metadata',{}).get('location_status','unavailable')})
    if legacy:
        for did in legacy:
            source=next(s for s in manifest['sources'] if s['document_id']==did)
            verify_legacy_projection(did,source['projection_hash'])
        token=current_manifest.set(None)
        try:
            effective=legacy_search_filters(tool,query,filters,legacy)
            for row in (tool.search(query,top_k=top_k,mode=mode,filters=effective) if effective['doc_ids'] else []):
                source=next((s for s in manifest['sources'] if s['document_id']==row.get('doc_id')),None)
                if source is None:raise HTTPException(409,'unverified_evidence')
                rows.append(dict(row,source=source))
        finally:current_manifest.reset(token)
    check()
    # A local reranker only sees sources already authorised above.
    if tool.reranker and rows and len(legacy)<len(manifest['sources']):rows=tool._rerank(query,rows,ctx.trace_id)
    return rows[:top_k]


def scoped_tool(tool,arguments):
    manifest=current_manifest.get()
    if manifest is None:return None
    check();sources={s['document_id']:s for s in manifest['sources']}
    if tool.name.startswith('wiki_') or tool.name in {'query_table_cells','calculate_from_evidence','inspect_document_region'}:
        result=tool.execute(**arguments);check();return result
    if tool.name in {'calculate','compare_evidence'}:
        result=tool.execute(**arguments)
        check()
        return result
    if tool.name=='list_documents':
        return {'documents':[{'doc_id':s['document_id'],'source_scope':s['source_scope'],'version':s['version']} for s in sources.values()]}
    requested=arguments.get('doc_id') or arguments.get('document_id')
    if requested and requested not in sources:raise HTTPException(404,'source_not_found')
    private=any(s['source_scope']!='enterprise' for s in sources.values())
    if requested:
        with catalog().transaction() as cur:doc,kb,v=catalog().version(cur,current_access_context.get(),requested)
        if v['collection_name']!='doc_chunks' and tool.name=='get_document_outline':
            data=catalog().objects.get_bytes(v['projection_key'])
            if digest(data)!=v['projection_hash']:raise HTTPException(409,'projection_hash_mismatch')
            projection=json.loads(data)
            if tool.name=='get_document_outline':
                return {'doc_id':requested,'title':doc['title'],'outline':[b.get('text','') for b in projection.get('content_blocks',[]) if b.get('block_type')=='heading']}
            pages=arguments.get('page_range') or []
            content=projection['content']
            if pages:
                start,end=pages if len(pages)==2 else (pages[0],pages[0])
                if start<1 or end<start:raise ValueError('invalid page range')
                content='\n'.join(b.get('text','') for b in projection.get('content_blocks',[]) if start<=int(b.get('page_number') or 0)<=end)
            return {'doc_id':requested,'title':doc['title'],'source_url':projection['source_url'],'content':content,'page_range':pages}
    if tool.name in {'search_tables','get_document','get_document_outline'}:
        result=tool.execute(**arguments);check()
        if tool.name=='get_document' and requested:
            result=dict(result,source=sources[requested])
        if tool.name=='search_tables':
            for table in result.get('tables',[]):
                if table.get('doc_id') not in sources:raise HTTPException(404,'source_not_found')
                table['source']=sources[table['doc_id']]
        return result
    if private:raise HTTPException(409,'scoped_tool_unavailable')
    raise HTTPException(409,'scoped_tool_unavailable')
