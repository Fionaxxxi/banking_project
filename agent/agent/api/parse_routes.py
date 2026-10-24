"""Authorized parse diagnostics, reviewed corrections and private previews."""
import json
from typing import Literal,Annotated
from fastapi import APIRouter,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel,ConfigDict,Field,field_validator
from agent.authz.context import current_access_context
from agent.knowledge.runtime import catalog,enabled
from agent.knowledge.catalog import digest
from agent.knowledge.parsing import load_run,review

router=APIRouter(prefix='/knowledge/documents',tags=['parse-quality'])


def service():
    if not enabled():raise HTTPException(503,'knowledge_v2_unavailable')
    return catalog()


class ParseReview(BaseModel):
    model_config=ConfigDict(extra='forbid')
    run_id:str=Field(min_length=1,max_length=128)
    expected_projection_hash:str=Field(pattern=r'^[a-f0-9]{64}$')
    decision:Literal['approve','reject']
    reason:str=Field(min_length=5,max_length=2000)
    table_decisions:dict[str,Literal['accepted','rejected']]=Field(default_factory=dict)
    corrections:dict[str,Annotated[str,Field(max_length=4096)]]=Field(default_factory=dict,max_length=1000)

    @field_validator('reason')
    @classmethod
    def substantive_reason(cls,value):
        if len(value.strip())<5:raise ValueError('review_reason_required')
        return value.strip()


@router.get('/{did}/versions/{vid}/parse')
def parse_result(did:str,vid:str,response:Response,chunk_id:str|None=None):
    response.headers['Cache-Control']='private, no-store'
    ctx=current_access_context.get();cat=service()
    row,data,doc,kb,v=load_run(cat,ctx,did,vid)
    result=data['metadata']['parse_result_v2']
    # Internal object keys and file paths are not part of the public contract.
    for page in result['pages']:
        page['preview_ref']=f'/api/knowledge/documents/{did}/versions/{vid}/previews/{page["page_number"]}' if page['preview_ref'] else None
    with cat.transaction() as cur:
        cat.version(cur,ctx,did,vid)
        cur.execute('SELECT review_id,actor_id,reason,decision,original_hash,reviewed_hash,changes,created_at FROM knowledge_parse_reviews WHERE tenant_id=%s AND version_id=%s AND run_id=%s',(ctx.tenant_id,vid,row['run_id']))
        reviews=cur.fetchall()
    selected=next((c.get('metadata',{}).get('source_regions',[]) for c in data.get('chunks',[]) if c['chunk_id']==chunk_id),[])
    return dict(result=result,projection_hash=row['projection_hash'],status=row['status'],reviews=reviews,selected_regions=selected,
                can_approve=(kb['scope']!='enterprise' or 'admin' in ctx.roles) and row['status']=='needs_review' and not result['failed_pages'] and result['acceptance']!='failed')


@router.get('/{did}/versions/{vid}/previews/{page}')
def preview(did:str,vid:str,page:int):
    cat=service();ctx=current_access_context.get()
    row,data,doc,kb,v=load_run(cat,ctx,did,vid)
    target=next((p for p in row['previews'] if p['page_number']==page),None)
    if not target:raise HTTPException(404,'preview_unavailable')
    image=cat.objects.get_bytes(target['object_key'])
    if digest(image)!=target['sha256']:raise HTTPException(409,'preview_hash_mismatch')
    with cat.transaction() as cur:cat.version(cur,ctx,did,vid)
    return Response(image,media_type='image/png',headers={'Cache-Control':'private, no-store'})


@router.post('/{did}/versions/{vid}/review')
def review_result(did:str,vid:str,body:ParseReview):
    return review(service(),current_access_context.get(),did,vid,body)
