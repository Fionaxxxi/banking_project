"""Offline review API. No online Agent Wiki tools are enabled in M4."""
from fastapi import APIRouter, Depends, Response
from agent.authz.context import current_access_context
from agent.knowledge.runtime import catalog
from agent.knowledge import wiki_service as wiki
from agent.knowledge.wiki_contracts import WikiBuildRequest, WikiReviewRequest, WikiPublishRequest


def no_store(response: Response):
    response.headers['Cache-Control'] = 'private, no-store'


router = APIRouter(prefix='/wiki', tags=['offline-wiki'], dependencies=[Depends(no_store)])


@router.post('/builds', status_code=202)
def build(body: WikiBuildRequest):
    return wiki.submit(catalog(), current_access_context.get(), body)


@router.get('/builds/{bid}')
def read_build(bid: str):
    row = wiki.get(catalog(), current_access_context.get(), bid)
    result={k: row[k] for k in ('build_id','kb_id','input_hash','status','result','review','job_id','error_code')}
    with catalog().transaction() as cur:
        publication=cur.execute('SELECT generation FROM knowledge_wiki_publications WHERE tenant_id=%s AND partition_id=%s',(current_access_context.get().tenant_id,row['partition_id'])).fetchone()
    result['publication_generation']=publication['generation'] if publication else 0
    if row['result']:
        result['result']=dict(row['result'],pages=[wiki.page_view(row,p) for p in row['result']['pages']])
    return result


@router.get('/builds/{bid}/pages/{pid}/sources')
def sources(bid:str,pid:str):
    cat=catalog();ctx=current_access_context.get();row=wiki.get(cat,ctx,bid)
    from fastapi import HTTPException
    pages=row['result']['pages'] if row['result'] else []
    page=next((p for p in pages if p['page_id']==pid),None)
    if page is None:raise HTTPException(404,'wiki_page_unavailable')
    wiki.current(cat,ctx,row)
    return dict(sources=page['source_dependencies'],claims=page['claims'],citation_authority=False)


@router.post('/builds/{bid}/review')
def review(bid: str, body: WikiReviewRequest):
    return wiki.review(catalog(), current_access_context.get(), bid, body)


@router.post('/builds/{bid}/publish')
def publish(bid: str, body: WikiPublishRequest):
    return wiki.publish(catalog(), current_access_context.get(), bid, body)


@router.post('/builds/{bid}/projection/rebuild')
def rebuild(bid:str,body:WikiPublishRequest):
    return wiki.rebuild_projection(catalog(),current_access_context.get(),bid,body)


@router.get('/search')
def search(knowledge_base_id: str, query: str = ''):
    return wiki.search(catalog(), current_access_context.get(), knowledge_base_id, query[:300])
