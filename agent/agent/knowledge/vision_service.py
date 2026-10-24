"""Owner-scoped queued vision with transactional reservations and explicit consent."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from uuid import uuid4
from fastapi import HTTPException
from agent.knowledge import m3_store
from agent.knowledge.catalog import canonical,digest,Catalog
from agent.knowledge.vision_backend import available,PROMPT_VERSION,MAX_PIXELS,MAX_OUTPUT_TOKENS


def policy(cat,ctx,kid,update=None):
    with cat.transaction() as cur:
        cat.library(cur,ctx,kid,write=update is not None)
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('vision-policy:'+ctx.tenant_id+':'+kid,))
        cur.execute('SELECT * FROM knowledge_vision_policies WHERE tenant_id=%s AND kb_id=%s',(ctx.tenant_id,kid));row=cur.fetchone()
        revision=row['revision'] if row else 0
        if update is not None:
            if revision!=update.expected_revision:raise HTTPException(409,'policy_revision_conflict')
            cur.execute('INSERT INTO knowledge_vision_policies(tenant_id,kb_id,remote_allowed,revision,updated_by) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(tenant_id,kb_id) DO UPDATE SET remote_allowed=EXCLUDED.remote_allowed,revision=EXCLUDED.revision,updated_by=EXCLUDED.updated_by,updated_at=NOW()', (ctx.tenant_id,kid,update.remote_allowed,revision+1,ctx.user_id))
            return dict(remote_allowed=update.remote_allowed,revision=revision+1)
        return dict(remote_allowed=bool(row and row['remote_allowed']),revision=revision)


def submit(cat,ctx,did,request):
    _,kb,v,source=m3_store.current(cat,ctx,did)
    if Path(v['filename']).suffix.lower() not in {'.pdf','.png','.jpg','.jpeg','.webp'}:raise HTTPException(422,'vision_format_unsupported')
    consent=policy(cat,ctx,kb['kb_id'])
    if not consent['remote_allowed']:raise HTTPException(403,'remote_vision_consent_required')
    if not available():raise HTTPException(503,'vision_backend_unavailable')
    model=os.environ['VISION_MODEL']
    fingerprint=digest(canonical([source,request.model_dump(exclude={'idempotency_key'})]))
    cache=digest(canonical([ctx.tenant_id,ctx.user_id,source,request.question,request.page,request.bbox,model,PROMPT_VERSION,consent['revision'],MAX_PIXELS,MAX_OUTPUT_TOKENS]))
    with cat.transaction() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('vision-submit:'+ctx.tenant_id,))
        cat.principal(cur,ctx)
        cur.execute('SELECT * FROM knowledge_vision_requests WHERE tenant_id=%s AND actor_id=%s AND idempotency_key=%s',(ctx.tenant_id,ctx.user_id,request.idempotency_key));old=cur.fetchone()
        if old:
            if old['request_hash']!=fingerprint:raise HTTPException(409,'idempotency_conflict')
            return dict(analysis_id=old['analysis_id'],job_id=old['job_id'],reused=True)
        cur.execute("SELECT r.* FROM knowledge_vision_requests r JOIN knowledge_m3_artifacts a ON a.tenant_id=r.tenant_id AND a.artifact_id=r.analysis_id AND a.state='active' WHERE r.tenant_id=%s AND r.actor_id=%s AND r.cache_key=%s ORDER BY r.created_at DESC LIMIT 1",(ctx.tenant_id,ctx.user_id,cache));old=cur.fetchone()
        if old:
            cat.validate_artifact(ctx,old['analysis_id'])
            return dict(analysis_id=old['analysis_id'],job_id=old['job_id'],reused=True)
        cur.execute("SELECT payload->>'user_id' AS actor FROM platform_jobs WHERE tenant_id=%s AND job_type='vision_analysis' AND status IN ('queued','running','paused')",(ctx.tenant_id,));queued=cur.fetchall()
        if len(queued)>=16 or sum(r['actor']==ctx.user_id for r in queued)>=4:raise HTTPException(429,'vision_queue_limit')
        cur.execute('INSERT INTO knowledge_vision_budgets(tenant_id,actor_id,day) VALUES(%s,%s,CURRENT_DATE) ON CONFLICT DO NOTHING',(ctx.tenant_id,ctx.user_id))
        cur.execute('UPDATE knowledge_vision_budgets SET reserved_calls=reserved_calls+1,reserved_output_tokens=reserved_output_tokens+%s,reserved_pixels=reserved_pixels+%s WHERE tenant_id=%s AND actor_id=%s AND day=CURRENT_DATE AND reserved_calls<20 AND reserved_output_tokens+%s<=14000 AND reserved_pixels+%s<=80000000 RETURNING *',(MAX_OUTPUT_TOKENS,MAX_PIXELS,ctx.tenant_id,ctx.user_id,MAX_OUTPUT_TOKENS,MAX_PIXELS))
        if not cur.fetchone():raise HTTPException(429,'vision_daily_budget_exhausted')
        cur.execute('INSERT INTO knowledge_vision_tenant_budgets(tenant_id,day) VALUES(%s,CURRENT_DATE) ON CONFLICT DO NOTHING',(ctx.tenant_id,))
        cur.execute('UPDATE knowledge_vision_tenant_budgets SET reserved_calls=reserved_calls+1,reserved_output_tokens=reserved_output_tokens+%s,reserved_pixels=reserved_pixels+%s WHERE tenant_id=%s AND day=CURRENT_DATE AND reserved_calls<200 AND reserved_output_tokens+%s<=140000 AND reserved_pixels+%s<=800000000 RETURNING *',(MAX_OUTPUT_TOKENS,MAX_PIXELS,ctx.tenant_id,MAX_OUTPUT_TOKENS,MAX_PIXELS))
        if not cur.fetchone():raise HTTPException(429,'vision_tenant_budget_exhausted')
        aid='vision-'+uuid4().hex;jid='job-'+uuid4().hex
        payload=dict(user_id=ctx.user_id,source=source,analysis_id=aid,question=request.question,page=request.page,bbox=request.bbox,policy_revision=consent['revision'],model=model)
        cur.execute("INSERT INTO platform_jobs(id,tenant_id,job_type,resource_id,payload,max_attempts,idempotency_key) VALUES(%s,%s,'vision_analysis',%s,%s::jsonb,1,%s)",(jid,ctx.tenant_id,did,json.dumps(payload),aid))
        cur.execute('INSERT INTO platform_outbox(job_id,tenant_id,priority,payload) VALUES(%s,%s,5,%s::jsonb)',(jid,ctx.tenant_id,json.dumps({'job_id':jid})))
        cur.execute("INSERT INTO platform_job_events(job_id,event_type,payload) VALUES(%s,'queued','{}'::jsonb)",(jid,))
        cur.execute('INSERT INTO knowledge_vision_requests(tenant_id,actor_id,idempotency_key,request_hash,analysis_id,job_id,cache_key,sources,policy_revision) VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)',(ctx.tenant_id,ctx.user_id,request.idempotency_key,fingerprint,aid,jid,cache,json.dumps([source]),consent['revision']))
        cur.execute("INSERT INTO knowledge_vision_usage(tenant_id,analysis_id,pixel_estimate,output_token_reservation,backend,model_id) VALUES(%s,%s,%s,%s,'remote',%s)",(ctx.tenant_id,aid,MAX_PIXELS,MAX_OUTPUT_TOKENS,model))
    return dict(analysis_id=aid,job_id=jid,reused=False)


def guard(cat,ctx,job):
    from agent.knowledge.parsing import lease
    with cat.transaction() as cur:lease(cur,job)
    cat.validate_sources(ctx,[job.payload['source']])
    consent=policy(cat,ctx,job.payload['source']['knowledge_base_id'])
    if not consent['remote_allowed'] or consent['revision']!=job.payload['policy_revision']:raise ValueError('vision_policy_changed')
    if os.getenv('VISION_MODEL')!=job.payload['model']:raise ValueError('vision_model_changed')


def run(job,dsn):
    from agent.authz.models import AccessContext
    from agent.knowledge.multimodal_contracts import VisionResult
    from agent.schemas.location import SourceRegion
    from storage.object_store import get_object_store
    cat=Catalog(dsn,get_object_store());ctx=AccessContext(user_id=job.payload['user_id'],tenant_id=job.tenant_id)
    start=time.monotonic();process=None;error=None
    try:
        guard(cat,ctx,job)
        # A global database lease spans the actual subprocess lifetime.
        with cat.transaction() as cur:
            cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended('knowledge-vision-resource',0)) AS acquired")
            while not cur.fetchone()['acquired']:
                guard(cat,ctx,job)
                if time.monotonic()-start>90:raise ValueError('vision_timeout')
                time.sleep(.5)
                cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended('knowledge-vision-resource',0)) AS acquired")
            _,_,version,_=m3_store.current(cat,ctx,job.resource_id)
            content=cat.objects.get_bytes(version['object_key'])
            if digest(content)!=version['content_hash']:raise ValueError('source_hash_mismatch')
            with tempfile.TemporaryDirectory(prefix='vision-') as directory:
                path=Path(directory)/('source'+Path(version['filename']).suffix.lower());path.write_bytes(content)
                input_path=Path(directory)/'input.json';output_path=Path(directory)/'result.json'
                input_path.write_text(json.dumps(dict(path=str(path),page=job.payload['page'],bbox=job.payload['bbox'],question=job.payload['question'])),encoding='utf-8')
                guard(cat,ctx,job)
                child_env=dict(os.environ,VISION_PARENT_PID=str(os.getpid()))
                from agent.knowledge.vision_process import execute
                execute([sys.executable,'-m','agent.knowledge.vision_backend',str(input_path),str(output_path)],lambda:guard(cat,ctx,job),timeout=max(.1,90-(time.monotonic()-start)),env=child_env)
                result=json.loads(output_path.read_text(encoding='utf-8'))
                if result.get('error'):raise ValueError(result['error'])
            guard(cat,ctx,job)
            usage=result.pop('usage',{});pixels=result.pop('pixels')
            payload=VisionResult(analysis_id=job.payload['analysis_id'],document_version_id=job.payload['source']['document_version_id'],input_region=SourceRegion(page_number=job.payload['page'],bbox=job.payload['bbox']),model_id=job.payload['model'],prompt_version=PROMPT_VERSION,usage=dict(actual_pixels=pixels,**usage),**result).model_dump(mode='json')
            payload['sources']=[job.payload['source']]
            m3_store.persist(cat,ctx,job.payload['analysis_id'],'vision_analysis',payload['sources'],payload,job)
            cur.execute("UPDATE knowledge_vision_usage SET usage_status='reported',actual_pixels=%s,actual_input_tokens=%s,actual_output_tokens=%s,elapsed_ms=%s WHERE tenant_id=%s AND analysis_id=%s",(pixels,usage.get('prompt_tokens'),usage.get('completion_tokens'),(time.monotonic()-start)*1000,ctx.tenant_id,job.payload['analysis_id']))
        return dict(analysis_id=job.payload['analysis_id'],status='needs_review')
    except Exception as exc:
        known={'vision_resource_busy','source_hash_mismatch','vision_policy_changed','vision_model_changed','vision_timeout','vision_oom','vision_provider_access_or_quota','vision_provider_error','vision_backend_unavailable','page_unavailable','vision_analysis_failed'}
        error=str(exc) if str(exc) in known else 'vision_cancelled_or_source_unavailable'
        raise ValueError(error) from None
    finally:
        if process is not None and process.poll() is None:
            if os.name=='nt':process.kill()
            else:os.killpg(process.pid,signal.SIGKILL)
            process.wait(timeout=5)
        if error:
            with cat.transaction() as cur:
                cur.execute("UPDATE knowledge_vision_usage SET usage_status='unknown',error_code=%s,elapsed_ms=%s WHERE tenant_id=%s AND analysis_id=%s",(error,(time.monotonic()-start)*1000,ctx.tenant_id,job.payload['analysis_id']))
