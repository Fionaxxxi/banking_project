"""M2 immutable parse receipts and explicitly reviewed publication candidates."""
import json
import os
from pathlib import Path
from uuid import uuid4
from fastapi import HTTPException
from agent.knowledge.catalog import canonical, digest


def enabled():
    return os.getenv('KNOWLEDGE_PARSE_V2_ENABLED','false').lower()=='true'


def lease(cur,job):
    cur.execute("SELECT 1 FROM platform_jobs WHERE id=%s AND worker_id=%s AND version=%s AND status='running' AND NOT cancel_requested FOR UPDATE",
                (job.id,job.worker_id,job.version))
    if not cur.fetchone():raise ValueError('stale_worker_fence')


def load_run(cat,ctx,did,vid,run_id=None):
    with cat.transaction() as cur:
        doc,kb,v=cat.version(cur,ctx,did,vid)
        cur.execute('SELECT * FROM knowledge_parse_runs WHERE tenant_id=%s AND version_id=%s '+('AND run_id=%s ' if run_id else '')+'ORDER BY created_at DESC LIMIT 1',
                    (ctx.tenant_id,vid,run_id) if run_id else (ctx.tenant_id,vid))
        row=cur.fetchone()
        if not row:raise HTTPException(404,'parse_result_unavailable')
    data=cat.objects.get_bytes(row['projection_key'])
    if digest(data)!=row['projection_hash']:raise HTTPException(409,'parse_projection_changed')
    with cat.transaction() as cur:cat.version(cur,ctx,did,vid)
    return row,json.loads(data),doc,kb,v


def prepare(cat,ctx,job,did,vid,v,path,preview_directory):
    from models.document import Document
    from parsing.contracts import ParseRequest,ParseResult
    from parsing.isolation import parse_isolated
    from parsing.chunks import chunk_parsed_document
    approved=job.payload.get('approved_parse_run_id')
    if approved:
        row,projection,doc,kb,current=load_run(cat,ctx,did,vid,approved)
        if row['status']!='accepted':raise ValueError('parse_not_approved')
        return Document.model_validate(projection),ParseResult.model_validate(projection['metadata']['parse_result_v2'])
    run='parse-'+uuid4().hex
    request=ParseRequest(document_id=did,document_version_id=vid,parse_run_id=run,
                         source_object_ref=vid,trace_id=job.id)
    parsed,result=parse_isolated(path,request,preview_directory,os.getenv('KNOWLEDGE_OCR_TESSDATA'))
    parsed.title=Path(v['filename']).stem
    chunk_parsed_document(parsed,result,chunk_size=500,overlap=100,semantic_embedder=False)
    parsed.metadata['parse_result_v2']=result.model_dump(mode='json')
    parsed.source_url=f'/api/knowledge/documents/{did}/versions/{vid}/source'
    parsed.metadata['parse_run_id']=run
    projection=parsed.model_dump(mode='json');projection['parse_run_id']=run
    data=canonical(projection);ph=digest(data)
    prefix=v['object_key'].rsplit('/source/',1)[0]+'/parse/'+run
    previews=[]
    for page in result.pages:
        if page.preview_ref:
            image=(Path(preview_directory)/page.preview_ref).read_bytes()
            previews.append(dict(page_number=page.page_number,object_key=prefix+'/previews/'+page.preview_ref,sha256=digest(image)))
    key=prefix+'/'+ph+'.json'
    with cat.transaction() as cur:
        lease(cur,job);cat._document(cur,ctx,did)
        cur.execute("INSERT INTO knowledge_parse_runs(tenant_id,version_id,run_id,status,projection_key,projection_hash,original_projection_hash,previews) VALUES(%s,%s,%s,'writing',%s,%s,%s,%s::jsonb)",
                    (ctx.tenant_id,vid,run,key,ph,ph,json.dumps(previews)))
    cat.objects.put_bytes(key,data,'application/json')
    for preview,page in zip(previews,[p for p in result.pages if p.preview_ref]):
        cat.objects.put_bytes(preview['object_key'],(Path(preview_directory)/page.preview_ref).read_bytes(),'image/png')
    with cat.transaction() as cur:
        lease(cur,job);cat._document(cur,ctx,did)
        cur.execute('UPDATE knowledge_parse_runs SET status=%s WHERE tenant_id=%s AND version_id=%s AND run_id=%s',
                    ('accepted' if result.acceptance=='accepted' else 'needs_review',ctx.tenant_id,vid,run))
        if result.acceptance!='accepted':
            cur.execute("UPDATE knowledge_versions SET status='needs_review',parse_run_id=%s,error_code='parse_quality_review' WHERE tenant_id=%s AND version_id=%s AND status='parsing'",(run,ctx.tenant_id,vid))
    return parsed,result


def cleanup(cat,tenant,vid):
    with cat.transaction() as cur:
        cur.execute('SELECT * FROM knowledge_parse_runs WHERE tenant_id=%s AND version_id=%s',(tenant,vid));runs=cur.fetchall()
        cur.execute('SELECT reviewed_projection_key FROM knowledge_parse_reviews WHERE tenant_id=%s AND version_id=%s',(tenant,vid));reviews=cur.fetchall()
    for run in runs:
        cat.objects.delete(run['projection_key'])
        cat.objects.delete(run['projection_key'].rsplit('/',1)[0]+'/'+run['original_projection_hash']+'.json')
        for preview in run['previews']:cat.objects.delete(preview['object_key'])
    for review in reviews:
        if review['reviewed_projection_key']:cat.objects.delete(review['reviewed_projection_key'])


def review(cat,ctx,did,vid,body):
    from models.document import Document
    from parsing.contracts import ParseResult
    from parsing.quality import normalize
    from parsing.chunks import chunk_parsed_document
    row,original,doc,kb,v=load_run(cat,ctx,did,vid,body.run_id)
    if row['projection_hash']!=body.expected_projection_hash:raise HTTPException(409,'parse_projection_changed')
    result=ParseResult.model_validate(original['metadata']['parse_result_v2'])
    if body.decision=='approve' and (result.failed_pages or result.acceptance=='failed'):raise HTTPException(409,'incomplete_parse_cannot_be_approved')
    with cat.transaction() as cur:
        cur.execute('SELECT * FROM knowledge_parse_reviews WHERE tenant_id=%s AND version_id=%s AND run_id=%s',(ctx.tenant_id,vid,body.run_id))
        previous=cur.fetchone()
    if previous and (row['status']!='writing' or previous['changes']!=body.model_dump() or previous['actor_id']!=ctx.user_id):raise HTTPException(409,'review_already_decided')
    parsed=Document.model_validate(original);rid=previous['review_id'] if previous else 'review-'+uuid4().hex
    table_ids={t.table_id for t in result.tables};cell_ids={c.cell_id for t in result.tables for c in t.cells}
    if not set(body.table_decisions)<=table_ids or not set(body.corrections)<=cell_ids:raise HTTPException(422,'unknown_review_target')
    if body.decision=='approve':
        if any(t.acceptance=='review' and t.table_id not in body.table_decisions for t in result.tables):raise HTTPException(422,'table_review_decisions_required')
        for table in result.tables:
            if table.acceptance=='rejected' and body.table_decisions.get(table.table_id)=='accepted':raise HTTPException(409,'invalid_table_structure')
            table.acceptance=body.table_decisions.get(table.table_id,table.acceptance)
            for cell in table.cells:
                if cell.cell_id in body.corrections:
                    cell.original_extracted_text=cell.raw_text;cell.raw_text=body.corrections[cell.cell_id];cell.review_id=rid
                    cell.normalized_value,cell.value_type,cell.normalization_error=normalize(cell.raw_text)
            block=next(b for b in parsed.content_blocks if b.table_id==table.table_id)
            matrix=([block.headers] if block.headers else [])+block.rows
            for cell in table.cells:
                matrix[cell.row_index][cell.column_index]=cell.raw_text
            block.metadata['table_acceptance']=table.acceptance
            block.metadata['review_id']=rid
        for page in result.pages:
            if page.status=='needs_review':page.status='processed';page.diagnostics.append(dict(code='review_acknowledged',review_id=rid))
        result.acceptance='accepted'
        parsed.content='\n\n'.join(b.to_markdown() for b in parsed.content_blocks if not b.is_empty)
        for block in result.blocks:
            cb=next(b for b in parsed.content_blocks if b.block_id==block.block_id)
            block.display_text=block.index_text=cb.to_markdown()
        parsed.metadata['parse_result_v2']=result.model_dump(mode='json')
        chunk_parsed_document(parsed,result,chunk_size=500,overlap=100,semantic_embedder=False)
    reviewed=parsed.model_dump(mode='json');reviewed['parse_run_id']=result.parse_run_id
    data=canonical(reviewed);ph=digest(data)
    key=row['projection_key'].rsplit('/',1)[0]+'/review-'+ph+'.json'
    with cat.transaction() as cur:
        current,k=cat._document(cur,ctx,did,write=True,lock=True)
        if current['active_version']!=v['expected_version']:raise HTTPException(409,'version_conflict')
        cur.execute('SELECT status FROM knowledge_parse_runs WHERE tenant_id=%s AND version_id=%s AND run_id=%s FOR UPDATE',(ctx.tenant_id,vid,body.run_id))
        status=cur.fetchone()['status']
        if status!='needs_review' and not (previous and status=='writing'):raise HTTPException(409,'review_already_decided')
        if previous:
            if previous['reviewed_hash']!=ph:raise HTTPException(409,'review_recovery_hash_mismatch')
        else:
            cur.execute('INSERT INTO knowledge_parse_reviews VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,NOW())',
                        (rid,ctx.tenant_id,vid,body.run_id,ctx.user_id,body.reason,body.decision,row['projection_hash'],ph,body.model_dump_json(),key))
        # Durable row is committed before the immutable object write below.
        cur.execute("UPDATE knowledge_parse_runs SET status='writing' WHERE tenant_id=%s AND version_id=%s AND run_id=%s",(ctx.tenant_id,vid,body.run_id))
    cat.objects.put_bytes(key,data,'application/json')
    job='job-'+uuid4().hex
    with cat.transaction() as cur:
        current,k=cat._document(cur,ctx,did,write=True,lock=True)
        if current['active_version']!=v['expected_version']:raise HTTPException(409,'version_conflict')
        cur.execute('UPDATE knowledge_parse_runs SET status=%s,projection_key=%s,projection_hash=%s WHERE tenant_id=%s AND version_id=%s AND run_id=%s',
                    ('accepted' if body.decision=='approve' else 'rejected',key,ph,ctx.tenant_id,vid,body.run_id))
        if body.decision=='reject':
            cur.execute("UPDATE knowledge_versions SET status='failed',error_code='quality_rejected' WHERE tenant_id=%s AND version_id=%s AND status='needs_review'",(ctx.tenant_id,vid))
            return {'status':'rejected','review_id':rid}
        payload=dict(document_id=did,version_id=vid,user_id=ctx.user_id,knowledge_base_id=kb['kb_id'],approved_parse_run_id=body.run_id)
        cur.execute("INSERT INTO platform_jobs(id,tenant_id,job_type,resource_id,payload,idempotency_key) VALUES(%s,%s,'knowledge_ingestion',%s,%s::jsonb,%s)",(job,ctx.tenant_id,did,json.dumps(payload),rid))
        cur.execute('INSERT INTO platform_outbox(job_id,tenant_id,payload) VALUES(%s,%s,%s::jsonb)',(job,ctx.tenant_id,json.dumps({'job_id':job})))
        cur.execute("UPDATE knowledge_versions SET status='uploaded',job_id=%s WHERE tenant_id=%s AND version_id=%s AND status='needs_review'",(job,ctx.tenant_id,vid))
    return {'status':'queued','review_id':rid,'job_id':job}
