"""Immutable derived objects, owner-bound receipts and current leaf validation."""
import json
from fastapi import HTTPException
from agent.knowledge.catalog import canonical,digest


def current(cat,ctx,did):
    with cat.transaction() as cur:
        doc,kb,v=cat.version(cur,ctx,did)
        if v['status']!='active' or not v['projection_key']:raise HTTPException(409,'active_source_required')
        source=cat.ref(ctx,doc,kb,v)
    return doc,kb,v,source


def projection(cat,ctx,did):
    doc,kb,v,source=current(cat,ctx,did)
    data=cat.objects.get_bytes(v['projection_key'])
    if digest(data)!=v['projection_hash']:raise HTTPException(409,'projection_hash_mismatch')
    cat.validate_sources(ctx,[source])
    return json.loads(data),source


def persist(cat,ctx,artifact_id,kind,sources,payload,job=None):
    cat.validate_sources(ctx,sources)
    data=canonical(payload);ph=digest(data)
    key=f'knowledge-m3/{digest(canonical([ctx.tenant_id,ctx.user_id]))}/{artifact_id}/{ph}.json'
    with cat.transaction() as cur:
        if job:
            from agent.knowledge.parsing import lease
            lease(cur,job)
        cur.execute("INSERT INTO knowledge_m3_artifacts(tenant_id,artifact_id,actor_id,kind,sources,object_key,object_hash,job_id) VALUES(%s,%s,%s,%s,%s::jsonb,%s,%s,%s) ON CONFLICT DO NOTHING",(ctx.tenant_id,artifact_id,ctx.user_id,kind,json.dumps(sources),key,ph,job.id if job else None))
        cur.execute('SELECT * FROM knowledge_m3_artifacts WHERE tenant_id=%s AND artifact_id=%s FOR UPDATE',(ctx.tenant_id,artifact_id));row=cur.fetchone()
        if row['actor_id']!=ctx.user_id or row['kind']!=kind or row['object_hash']!=ph or row['state']=='deleted':raise HTTPException(409,'immutable_artifact_conflict')
        if row['state']=='active':
            cat.validate_artifact(ctx,artifact_id)
            if digest(cat.objects.get_bytes(row['object_key']))!=ph:raise HTTPException(409,'derived_hash_mismatch')
            return payload
    try:
        cat.objects.put_bytes(key,data,'application/json')
        with cat.transaction() as cur:
            if job:
                from agent.knowledge.parsing import lease
                lease(cur,job)
            for source in sources:
                cat._document(cur,ctx,source['document_id'],lock=True)
                doc,kb,v=cat.version(cur,ctx,source['document_id'])
                if source!=cat.ref(ctx,doc,kb,v) or v['status']!='active':raise HTTPException(409,'source_changed')
            cur.execute("INSERT INTO knowledge_artifacts(tenant_id,artifact_id,actor_id,kind,sources) VALUES(%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING",(ctx.tenant_id,artifact_id,ctx.user_id,kind,json.dumps(sources)))
            cur.execute('SELECT actor_id,kind,sources,status FROM knowledge_artifacts WHERE tenant_id=%s AND artifact_id=%s FOR UPDATE',(ctx.tenant_id,artifact_id))
            proof=cur.fetchone()
            if proof['actor_id']!=ctx.user_id or proof['kind']!=kind or proof['sources']!=sources or proof['status']!='active':raise HTTPException(409,'immutable_artifact_conflict')
            cur.execute("UPDATE knowledge_m3_artifacts SET state='active' WHERE tenant_id=%s AND artifact_id=%s AND state<>'deleted'",(ctx.tenant_id,artifact_id))
            if cur.rowcount!=1:raise HTTPException(409,'artifact_deleted')
    except BaseException:
        cat.objects.delete(key)
        raise
    return payload


def load(cat,ctx,artifact_id):
    cat.validate_artifact(ctx,artifact_id)
    with cat.transaction() as cur:
        cur.execute("SELECT * FROM knowledge_m3_artifacts WHERE tenant_id=%s AND artifact_id=%s AND actor_id=%s AND state='active'",(ctx.tenant_id,artifact_id,ctx.user_id));row=cur.fetchone()
    if not row:raise HTTPException(404,'derived_artifact_unavailable')
    data=cat.objects.get_bytes(row['object_key'])
    if digest(data)!=row['object_hash']:raise HTTPException(409,'derived_hash_mismatch')
    cat.validate_artifact(ctx,artifact_id)
    return json.loads(data),row['sources']


def cleanup(cat,tenant,vid):
    with cat.transaction() as cur:
        cur.execute('SELECT artifact_id,object_key FROM knowledge_m3_artifacts WHERE tenant_id=%s AND sources @> %s::jsonb',(tenant,json.dumps([{'document_version_id':vid}])));rows=cur.fetchall()
        for row in rows:cur.execute("UPDATE knowledge_m3_artifacts SET state='deleted' WHERE tenant_id=%s AND artifact_id=%s",(tenant,row['artifact_id']))
    for row in rows:cat.objects.delete(row['object_key'])


def reconcile(cat):
    """Crash recovery also removes late writes after a deletion receipt."""
    from agent.authz.models import AccessContext
    with cat.transaction() as cur:
        cur.execute("SELECT * FROM knowledge_m3_artifacts WHERE state='deleted' OR state='active' OR (state='writing' AND created_at<NOW()-INTERVAL '10 minutes') ORDER BY created_at")
        rows=cur.fetchall()
    removed=0
    for row in rows:
        stale=row['state']!='active'
        if not stale:
            try:cat.validate_artifact(AccessContext(tenant_id=row['tenant_id'],user_id=row['actor_id']),row['artifact_id'])
            except HTTPException:stale=True
        if stale:
            with cat.transaction() as cur:
                cur.execute("UPDATE knowledge_m3_artifacts SET state='deleted' WHERE tenant_id=%s AND artifact_id=%s",(row['tenant_id'],row['artifact_id']))
            cat.objects.delete(row['object_key']);removed+=1
    return removed
