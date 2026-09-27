from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Query

from agent.authz.context import current_access_context
from agent.jobs.store import PostgresJobStore

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _store() -> PostgresJobStore:
    database_url = os.getenv("DATABASE_URL", "")
    if not database_url:
        raise HTTPException(status_code=503, detail="platform job backend is unavailable")
    return PostgresJobStore(database_url)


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
        "items": [{key: value for key, value in job.model_dump(mode="json").items() if key not in {"payload", "checkpoint"}} for job in result["items"]],
        "next_cursor": result["next_cursor"],
        "has_more": result["has_more"],
    }


@router.get("/{job_id}")
def get_job(job_id: str):
    context = current_access_context.get()
    job = _store().get(job_id, context.tenant_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    data = job.model_dump(mode="json")
    data.pop("payload", None)
    data.pop("checkpoint", None)
    return data


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str):
    context = current_access_context.get()
    if not _store().request_cancel(job_id, context.tenant_id):
        raise HTTPException(status_code=409, detail="job cannot be cancelled")
    return {"job_id": job_id, "status": "cancellation_requested"}
