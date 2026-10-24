"""M5 scope-specific rollout and request-manifest intersection. Navigation is never evidence."""
import os
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field
from agent.knowledge import wiki_service


class WikiQuery(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    query:str=Field(min_length=1,max_length=512)
    top_k:int=Field(default=5,ge=1,le=10)


class WikiPageRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    build_id:str=Field(min_length=1,max_length=150)
    page_id:str=Field(min_length=1,max_length=150)
    claim_id:str|None=Field(default=None,max_length=150)


class WikiEvidenceRequest(WikiPageRequest):
    query:str=Field(min_length=1,max_length=512)
    top_k:int=Field(default=5,ge=1,le=10)


def scope_enabled(scope):
    return os.getenv('KNOWLEDGE_WIKI_'+scope.upper()+'_ONLINE','false')=='true'


def authority():
    from agent.knowledge.runtime import current_manifest,check,catalog
    from agent.authz.context import current_access_context
    m=current_manifest.get()
    if not m or not m['sources']:raise HTTPException(409,'authorized_manifest_required')
    check()
    return catalog(),current_access_context.get(),m


def page(body):
    cat,ctx,m=authority()
    with cat.transaction() as cur:
        cat.principal(cur,ctx)
        cur.execute("SELECT * FROM knowledge_wiki_builds WHERE tenant_id=%s AND build_id=%s AND (actor_id=%s OR config->>'scope'='enterprise')",(ctx.tenant_id,body.build_id,ctx.user_id));row=cur.fetchone()
    if not row:raise HTTPException(404,'wiki_page_unavailable')
    wiki_service.current(cat,ctx,row)
    if not scope_enabled(row['config']['scope']):raise HTTPException(404,'wiki_page_unavailable')
    if row['status']!='published':raise HTTPException(409,'wiki_not_published')
    with cat.transaction() as cur:
        cur.execute('SELECT build_id FROM knowledge_wiki_publications WHERE tenant_id=%s AND partition_id=%s',(ctx.tenant_id,row['partition_id']));active=cur.fetchone()
    if not active or active['build_id']!=body.build_id:raise HTTPException(409,'wiki_revision_changed')
    allowed={s['document_version_id'] for s in m['sources']}
    # Full build closure includes titles/aliases/index counts; never hide just citations.
    if not {s['document_version_id'] for s in row['manifest']}<=allowed:raise HTTPException(404,'wiki_outside_manifest')
    found=next((p for p in row['result']['pages'] if p['page_id']==body.page_id),None)
    if not found:raise HTTPException(404,'wiki_page_unavailable')
    claims=found['claims']
    if body.claim_id:
        claims=[c for c in claims if c['claim_id']==body.claim_id]
        if not claims:raise HTTPException(404,'wiki_claim_unavailable')
    sources=found['source_dependencies'] if not body.claim_id else list({s['document_version_id']:s for c in claims for s in c['dependencies']}.values())
    wiki_service.current(cat,ctx,row)
    return row,dict(wiki_service.page_view(row,found),claims=claims),sources


def search(body):
    cat,ctx,m=authority();items=[];fallback=[]
    for kid,scope in sorted({(s['knowledge_base_id'],s['source_scope']) for s in m['sources']}):
        if not scope_enabled(scope):continue
        try:
            with cat.transaction() as cur:
                cur.execute("SELECT b.* FROM knowledge_wiki_publications p JOIN knowledge_wiki_builds b USING(tenant_id,build_id) WHERE p.tenant_id=%s AND p.kb_id=%s AND (p.actor_id=%s OR b.config->>'scope'='enterprise') AND b.status='published'",(ctx.tenant_id,kid,ctx.user_id));rows=cur.fetchall()
            for row in rows:
                wiki_service.current(cat,ctx,row)
                if not {s['document_version_id'] for s in row['manifest']}<={s['document_version_id'] for s in m['sources']}:continue
                with cat.transaction() as cur:
                    cur.execute('SELECT page FROM knowledge_wiki_projection WHERE tenant_id=%s AND build_id=%s ORDER BY page_id',(ctx.tenant_id,row['build_id']));projected=[r['page'] for r in cur.fetchall()]
                if projected!=sorted(row['result']['pages'],key=lambda p:p['page_id']):raise HTTPException(409,'wiki_projection_incomplete')
                for p in projected:
                    if not all(t in ' '.join([p['title'],*p['aliases']]).casefold() for t in body.query.casefold().split()):continue
                    request=WikiPageRequest(build_id=row['build_id'],page_id=p['page_id'])
                    _,p,_=page(request);items.append(dict(p,build_id=row['build_id']))
        except Exception:fallback.append('wiki_unavailable_use_original_search')
    from agent.knowledge.runtime import check
    check()
    return dict(items=items[:body.top_k],citation_authority=False,evidence_kind='wiki_navigation',fallback=fallback or ([] if items else ['no_published_wiki_use_original_search']))


def execute(name,body,search_tool=None):
    if name=='wiki_search':return search(body)
    row,p,sources=page(body)
    if name=='wiki_read_page':return dict(page=p,build_id=row['build_id'],citation_authority=False,evidence_kind='wiki_navigation')
    if name=='wiki_read_sources':return dict(sources=sources,claims=p['claims'],citation_authority=False,evidence_kind='wiki_navigation')
    # Only a real original search can return citation evidence.
    from agent.knowledge.runtime import current_manifest,scoped_search,check
    m=current_manifest.get();token=current_manifest.set(dict(m,sources=sources))
    try:rows=scoped_search(search_tool,body.query,body.top_k,'hybrid',{'doc_ids':[s['document_id'] for s in sources]})
    finally:current_manifest.reset(token)
    check()
    return dict(original_results=rows,query=body.query,citation_authority=True,evidence_kind='native_text')
