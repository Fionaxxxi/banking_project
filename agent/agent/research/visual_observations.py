"""Bounded retrieval of M3 observations; never promotes them to report evidence."""
import time


def await_observation(data,timeout=90):
    from agent.knowledge.runtime import catalog,check
    from agent.authz.context import current_access_context
    from agent.knowledge.m3_store import load
    from fastapi import HTTPException
    cat=catalog();ctx=current_access_context.get();start=time.monotonic()
    while time.monotonic()-start<timeout:
        check()
        with cat.transaction() as db:
            row=db.execute('SELECT status,payload FROM platform_jobs WHERE tenant_id=%s AND id=%s',
                           (ctx.tenant_id,data['job_id'])).fetchone()
        if not row or row['payload'].get('user_id')!=ctx.user_id or row['payload'].get('analysis_id')!=data['analysis_id']:
            raise HTTPException(404,'vision_observation_unavailable')
        if row['status']=='succeeded':
            payload,sources=load(cat,ctx,data['analysis_id']);check()
            from agent.knowledge.runtime import current_manifest
            if not {s['document_version_id'] for s in sources}<={s['document_version_id'] for s in current_manifest.get()['sources']}:
                raise HTTPException(404,'vision_observation_outside_manifest')
            return dict(analysis_id=data['analysis_id'],sources=sources,observation=payload,
                        citation_authority=False,review_status='needs_review')
        if row['status'] in {'failed','cancelled'}:
            return dict(analysis_id=data['analysis_id'],status='unavailable',citation_authority=False)
        time.sleep(1)
    return dict(analysis_id=data['analysis_id'],status='pending',citation_authority=False)
