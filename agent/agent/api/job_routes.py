from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Query

from agent.authz.context import current_access_context
from agent.jobs.store import PostgresJobStore
from agent.authz.store import permission_store

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _store() -> PostgresJobStore:
    database_url = os.getenv("DATABASE_URL", "")
    if not database_url:
        raise HTTPException(status_code=503, detail="platform job backend is unavailable")
    return PostgresJobStore(database_url)


def _can_read(job, *, manage=False):
    context = current_access_context.get()
    if job.tenant_id != context.tenant_id:
        return False
    if job.job_type.startswith('knowledge_') or job.job_type=='vision_analysis':
        if job.payload.get('user_id')!=context.user_id:return False
        from agent.knowledge.runtime import catalog
        try:
            with catalog().transaction() as cur:catalog().principal(cur,context)
            if job.job_type=='vision_analysis':catalog().validate_sources(context,[job.payload['source']])
            if job.job_type=='knowledge_wiki_build':
                from agent.knowledge.wiki_service import get
                get(catalog(),context,job.resource_id)
            return True
        except Exception:return False
    if "admin" in context.roles or job.payload.get("user_id") == context.user_id:
        return True
    if manage or not job.job_type.startswith("document_") or not job.resource_id:
        return False
    return permission_store.can_access_document(context.user_id, context.tenant_id, job.resource_id)


@router.get("")
def list_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = None,
    status: str | None = Query(default=None, pattern="^(queued|running|paused|succeeded|failed|cancelled)$"),
):
    context = current_access_context.get()
    try:
        result = _store().list_for_tenant(context.tenant_id, limit=limit, cursor=cursor, status=status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "items": [{key: value for key, value in job.model_dump(mode="json").items() if key not in {"payload", "checkpoint"}} for job in result["items"] if _can_read(job)],
        "next_cursor": result["next_cursor"],
        "has_more": result["has_more"],
    }


@router.get("/{job_id}")
def get_job(job_id: str):
    context = current_access_context.get()
    job = _store().get(job_id, context.tenant_id)
    if not job or not _can_read(job):
        raise HTTPException(status_code=404, detail="job not found")
    data = job.model_dump(mode="json")
    data.pop("payload", None)
    data.pop("checkpoint", None)
    return data


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str):
    context = current_access_context.get()
    job = _store().get(job_id, context.tenant_id)
    if not job or not _can_read(job, manage=True):
        raise HTTPException(status_code=404, detail="job not found")
    if not _store().request_cancel(job_id, context.tenant_id):
        raise HTTPException(status_code=409, detail="job cannot be cancelled")
    return {"job_id": job_id, "status": "cancellation_requested"}
