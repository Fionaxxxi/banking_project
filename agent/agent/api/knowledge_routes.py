import json
from fastapi import APIRouter,File,Form,UploadFile,HTTPException,Request
from fastapi.responses import Response
from pydantic import BaseModel,ConfigDict,Field
from typing import Literal
from agent.authz.context import current_access_context
from agent.knowledge.models import LibraryCreate,SourceSelection
from agent.knowledge.runtime import catalog,enabled
from agent.knowledge.catalog import digest

router=APIRouter(prefix='/knowledge',tags=['knowledge'])


def service():
    if not enabled():raise HTTPException(503,'knowledge_v2_unavailable')
    return catalog()


@router.get('/libraries')
def libraries():return {'items':service().list_libraries(current_access_context.get())}


@router.post('/libraries',status_code=201)
def create_library(body:LibraryCreate):return service().create_library(current_access_context.get(),body)


class LibraryRename(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=160)
    expected_revision:int=Field(ge=1)


@router.patch('/libraries/{kid}')
def rename(kid:str,body:LibraryRename):
    cat=service();ctx=current_access_context.get()
    with cat.transaction() as cur:
        cat.library(cur,ctx,kid,write=True)
        cur.execute('UPDATE knowledge_bases SET name=%s,revision=revision+1 WHERE tenant_id=%s AND kb_id=%s AND revision=%s RETURNING revision',(body.name,ctx.tenant_id,kid,body.expected_revision))
        row=cur.fetchone()
        if not row:raise HTTPException(409,'version_conflict')
        return {'knowledge_base_id':kid,'name':body.name,'revision':row['revision']}


@router.post('/attachment-contexts',status_code=201)
def attachment_context():
    from agent.knowledge.catalog import now_ms
    from uuid import uuid4
    cat=service();ctx=current_access_context.get();context='draft-'+uuid4().hex;expires=now_ms()+86400000
    with cat.transaction() as cur:
        cat.principal(cur,ctx)
        cur.execute('INSERT INTO knowledge_attachment_contexts VALUES(%s,%s,%s,%s)',(ctx.tenant_id,context,ctx.user_id,expires))
    return {'context_id':context,'expires_at_ms':expires}


class ACLEntry(BaseModel):
    model_config=ConfigDict(extra='forbid')
    subject_type:Literal['all','user','department']
    subject_id:str=Field(min_length=1,max_length=256)


class ACLUpdate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    entries:list[ACLEntry]


@router.put('/documents/{did}/acl')
def acl(did:str,body:ACLUpdate):return service().set_acl(current_access_context.get(),did,[e.model_dump() for e in body.entries])


@router.get('/libraries/{kb_id}/documents')
def documents(kb_id:str):
    cat=service();ctx=current_access_context.get()
    with cat.transaction() as cur:
        cat.library(cur,ctx,kb_id)
        cur.execute("SELECT doc_id AS document_id,title,active_version FROM knowledge_documents WHERE tenant_id=%s AND kb_id=%s AND status='active'",(ctx.tenant_id,kb_id))
        rows=cur.fetchall()
        visible=[]
        for row in rows:
            try:cat._document(cur,ctx,row['document_id']);visible.append(row)
            except HTTPException:continue
        return {'items':visible}


@router.post('/libraries/{kb_id}/documents',status_code=202)
async def upload(kb_id:str,request:Request,file:UploadFile=File(...),idempotency_key:str=Form(...),document_id:str|None=Form(None),expected_version:int|None=Form(None)):
    import asyncio
    if set((await request.form()).keys())-{'file','idempotency_key','document_id','expected_version'}:raise HTTPException(422,'unknown_upload_metadata')
    if document_id and (expected_version is None or expected_version<1):raise HTTPException(422,'expected_active_version_required')
    return await asyncio.to_thread(service().upload,current_access_context.get(),kb_id,await file.read(25*1024*1024+1),file.filename or 'document',idempotency_key,document_id=document_id,expected_version=expected_version)


@router.get('/documents/{did}/versions')
def versions(did:str):
    cat=service();ctx=current_access_context.get()
    with cat.transaction() as cur:
        cat._document(cur,ctx,did)
        cur.execute('SELECT version_id AS document_version_id,version,status,content_hash,chunk_count,error_code FROM knowledge_versions WHERE tenant_id=%s AND doc_id=%s ORDER BY version',(ctx.tenant_id,did))
        return {'items':cur.fetchall()}


@router.get('/documents/{did}/versions/{vid}/source')
def source(did:str,vid:str):
    cat=service();ctx=current_access_context.get()
    with cat.transaction() as cur:doc,kb,v=cat.version(cur,ctx,did,vid)
    content=cat.objects.get_bytes(v['object_key'])
    if digest(content)!=v['content_hash']:raise HTTPException(409,'content_hash_mismatch')
    with cat.transaction() as cur:cat.version(cur,ctx,did,vid)
    return Response(content,media_type=v['mime_type'],headers={'Cache-Control':'private, no-store','Content-Disposition':"inline; filename*=UTF-8''"+__import__('urllib.parse',fromlist=['quote']).quote(v['filename'])})


@router.get('/documents/{did}')
def document(did:str):
    cat=service();ctx=current_access_context.get()
    with cat.transaction() as cur:doc,kb,v=cat.version(cur,ctx,did)
    if v['status']!='active':raise HTTPException(409,'source_not_active')
    data=cat.objects.get_bytes(v['projection_key'])
    if digest(data)!=v['projection_hash']:raise HTTPException(409,'projection_hash_mismatch')
    projection=json.loads(data)
    with cat.transaction() as cur:
        _,_,current=cat.version(cur,ctx,did)
        if current['version_id']!=v['version_id']:raise HTTPException(409,'source_changed')
    return {'document_id':did,'title':doc['title'],'version':v['version'],'source':cat.ref(ctx,doc,kb,v),'content':projection['content'][:200000]}


@router.delete('/documents/{did}',status_code=202)
def delete(did:str):return service().delete(current_access_context.get(),did)


@router.delete('/libraries/{kid}',status_code=202)
def delete_library(kid:str):
    return service().delete_library(current_access_context.get(),kid)


class ArtifactCheck(BaseModel):
    model_config=ConfigDict(extra='forbid')
    artifact_ids:list[str]=Field(min_length=1,max_length=100)
    share:bool=False
    public_read:bool=False


@router.post('/artifacts/check')
def check_artifacts(body:ArtifactCheck):
    cat=service();ctx=current_access_context.get()
    for aid in body.artifact_ids:cat.validate_artifact(ctx,aid,share=body.share,public_read=body.public_read)
    return {'status':'authorized'}
