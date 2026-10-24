from types import SimpleNamespace
from fastapi import APIRouter,Response,Depends,HTTPException
from pydantic import Field
from agent.authz.context import current_access_context
from agent.knowledge.runtime import catalog,request_scope
from agent.knowledge.models import SourceSelection
from agent.knowledge import wiki_online,memory_v5


def no_store(response:Response):response.headers['Cache-Control']='private, no-store'
router=APIRouter(tags=['online-knowledge'],dependencies=[Depends(no_store)])


class OnlineSearch(wiki_online.WikiQuery):
    source_selection:SourceSelection=Field(default_factory=SourceSelection)


class OnlinePage(wiki_online.WikiPageRequest):
    source_selection:SourceSelection=Field(default_factory=SourceSelection)


@router.post('/wiki/online/search')
def search(body:OnlineSearch):
    with request_scope(SimpleNamespace(source_selection=body.source_selection,mode='chat')):
        from agent.knowledge.runtime import current_manifest
        manifest=current_manifest.get()
        if manifest is not None and not manifest['sources']:
            return dict(items=[],citation_authority=False,evidence_kind='wiki_navigation',fallback=['no_authorized_originals'])
        return wiki_online.search(wiki_online.WikiQuery.model_validate(body.model_dump(exclude={'source_selection'})))


@router.post('/wiki/online/page')
def page(body:OnlinePage):
    with request_scope(SimpleNamespace(source_selection=body.source_selection,mode='chat')):
        row,p,sources=wiki_online.page(wiki_online.WikiPageRequest.model_validate(body.model_dump(exclude={'source_selection'})))
        return dict(page=p,sources=sources,build_id=row['build_id'],citation_authority=False)


def memory_enabled():
    if not memory_v5.enabled():raise HTTPException(503,'versioned_memory_disabled')


@router.get('/memory/items',dependencies=[Depends(memory_enabled)])
def items():return dict(items=memory_v5.items(catalog(),current_access_context.get()),citation_authority=False)


@router.post('/memory/items',status_code=201,dependencies=[Depends(memory_enabled)])
def propose(body:memory_v5.MemoryProposal):return memory_v5.propose(catalog(),current_access_context.get(),body)


@router.post('/memory/items/{iid}/decision',dependencies=[Depends(memory_enabled)])
def decide(iid:str,body:memory_v5.MemoryDecision):return memory_v5.decide(catalog(),current_access_context.get(),iid,body)


@router.post('/memory/sessions/{sid}/invalidate',dependencies=[Depends(memory_enabled)])
def invalidate(sid:str):return memory_v5.invalidate(catalog(),current_access_context.get(),sid)
