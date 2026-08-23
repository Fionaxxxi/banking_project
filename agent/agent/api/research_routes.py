import asyncio
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import JSONResponse, StreamingResponse
from agent.research import ResearchApplication, ResearchRequest, ResearchStatus, get_research_application
from agent.authz.context import current_access_context
from agent.research.exporter import export_report

router = APIRouter(prefix="/research", tags=["research"])

def get_app() -> ResearchApplication:
    return get_research_application()

def _owned(job):
    context = current_access_context.get()
    if "admin" not in context.roles and (job.request.user_id != context.user_id or job.request.tenant_id != context.tenant_id):
        raise HTTPException(status_code=404, detail="research job not found")
    return job

@router.post("/jobs")
async def create_job(request: ResearchRequest, app: ResearchApplication = Depends(get_app)):
    context = current_access_context.get()
    request = request.model_copy(update={"user_id": context.user_id, "tenant_id": context.tenant_id})
    job = app.create(request)
    if job.status == ResearchStatus.READY:
        app.start(job.research_id)
    return job

@router.get("/jobs/{research_id}")
def get_job(research_id: str, app: ResearchApplication = Depends(get_app)):
    try: return _owned(app._required(research_id))
    except KeyError: raise HTTPException(status_code=404, detail="research job not found")

@router.post("/jobs/{research_id}/approve")
def approve_job(research_id: str, app: ResearchApplication = Depends(get_app)):
    try: _owned(app._required(research_id)); job = app.approve(research_id); app.start(research_id); return job
    except KeyError: raise HTTPException(status_code=404, detail="research job not found")
    except ValueError as exc: raise HTTPException(status_code=409, detail=str(exc))

@router.post("/jobs/{research_id}/run")
async def run_job(research_id: str, app: ResearchApplication = Depends(get_app)):
    try: _owned(app._required(research_id)); return await app.run(research_id)
    except KeyError: raise HTTPException(status_code=404, detail="research job not found")

@router.post("/jobs/{research_id}/cancel")
def cancel_job(research_id: str, app: ResearchApplication = Depends(get_app)):
    try:
        _owned(app._required(research_id)); return app.cancel(research_id)
    except KeyError: raise HTTPException(status_code=404, detail="research job not found")

@router.get("/jobs/{research_id}/events")
async def job_events(research_id: str, cursor: int = 0, stream: bool = False, app: ResearchApplication = Depends(get_app)):
    job = _owned(app._required(research_id))
    if not stream:
        events = app.store.list_events(research_id)
        return {"cursor": len(events), "events": events[cursor:]}

    async def event_stream():
        position = max(cursor, 0)
        while True:
            events = app.store.list_events(research_id)
            while position < len(events):
                event = events[position]
                position += 1
                yield f"id: {position}\nevent: {event.event}\ndata: {event.model_dump_json()}\n\n"
            latest = app.store.get(research_id)
            if latest and latest.status in {ResearchStatus.COMPLETED, ResearchStatus.FAILED, ResearchStatus.CANCELLED}:
                break
            yield ": keep-alive\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@router.get("/jobs/{research_id}/export")
def export_job(research_id: str, format: str = "markdown", app: ResearchApplication = Depends(get_app)):
    job = _owned(app._required(research_id))
    try:
        exported = export_report(job, format)
    except ValueError as exc:
        raise HTTPException(status_code=409 if "not complete" in str(exc) else 400, detail=str(exc))
    filename = f"{research_id}.{exported.extension}"
    return StreamingResponse(
        iter([exported.content]),
        media_type=exported.media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff"},
    )

@router.get("/jobs/{research_id}/evidence")
def job_evidence(research_id: str, app: ResearchApplication = Depends(get_app)):
    job = _owned(app._required(research_id))
    return [
        evidence.model_dump(mode="json")
        for evidence_id in job.evidence_ids
        if (evidence := app.evidence_store.get(evidence_id)) is not None
    ]
