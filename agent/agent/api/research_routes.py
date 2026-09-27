import asyncio
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import JSONResponse, StreamingResponse
from agent.research import (ResearchApplication, ResearchApprovalDecision,
                            ResearchPlanPatch, ResearchRequest, ResearchStatus,
                            get_research_application)
from agent.authz.context import current_access_context
from agent.authz.store import permission_store
from agent.research.exporter import export_report

router = APIRouter(prefix="/research", tags=["research"])

def get_app() -> ResearchApplication:
    return get_research_application()

def _owned(job):
    context = current_access_context.get()
    if "admin" not in context.roles and (job.request.user_id != context.user_id or job.request.tenant_id != context.tenant_id):
        raise HTTPException(status_code=404, detail="research job not found")
    return job

def _approval_access(job, *, require_decision: bool = False):
    context = current_access_context.get()
    if job.request.tenant_id != context.tenant_id and "admin" not in context.roles:
        raise HTTPException(status_code=404, detail="research job not found")
    stage = job.approval_stage.value if job.approval_stage else "plan"
    allowed, reason = permission_store.can_approve_research(
        tenant_id=job.request.tenant_id, creator_user_id=job.request.user_id,
        creator_department_id=job.request.requester_department_id,
        actor_user_id=context.user_id, stage=stage, actor_roles=context.roles,
    )
    if not allowed:
        if not require_decision and context.user_id == job.request.user_id:
            return job, False, reason
        raise HTTPException(status_code=403, detail=reason)
    return job, True, reason

@router.post("/jobs")
async def create_job(request: ResearchRequest, app: ResearchApplication = Depends(get_app)):
    context = current_access_context.get()
    policy = permission_store.research_approval_policy(context.tenant_id)
    request = request.model_copy(update={"user_id": context.user_id, "tenant_id": context.tenant_id,
        "requester_department_id": permission_store.user_department(context.user_id, context.tenant_id) or "",
        "requester_roles": sorted(context.roles),
        "approval_timeout_seconds": policy["timeout_seconds"], "approval_timeout_action": policy["timeout_action"]})
    job = app.create(request)
    if job.status == ResearchStatus.READY:
        app.start(job.research_id)
    return job

@router.get("/jobs/{research_id}")
def get_job(research_id: str, app: ResearchApplication = Depends(get_app)):
    try: return _owned(app._required(research_id))
    except KeyError: raise HTTPException(status_code=404, detail="research job not found")

@router.post("/jobs/{research_id}/approve")
async def approve_job(research_id: str, app: ResearchApplication = Depends(get_app)):
    try:
        current = app.enforce_approval_timeout(app._required(research_id))
        _approval_access(current, require_decision=True)
        context = current_access_context.get()
        job = app.approve(research_id, actor_user_id=context.user_id, expected_version=current.plan.version if current.plan else None)
        if job.status == ResearchStatus.READY:
            app.start(research_id)
        return job
    except KeyError: raise HTTPException(status_code=404, detail="research job not found")
    except ValueError as exc: raise HTTPException(status_code=409, detail=str(exc))

@router.get("/jobs/{research_id}/approval")
def get_approval(research_id: str, app: ResearchApplication = Depends(get_app)):
    try:
        job = app.enforce_approval_timeout(app._required(research_id))
        job, can_approve, authorization_reason = _approval_access(job)
    except KeyError:
        raise HTTPException(status_code=404, detail="research job not found")
    return {
        "research_id": job.research_id,
        "status": job.status,
        "execution_phase": job.execution_phase,
        "approval_stage": job.approval_stage,
        "approval_request_id": job.approval_request_id,
        "plan": job.plan,
        "approval_history": job.approval_history,
        "report": job.report,
        "draft_report": job.draft_report,
        "report_version": job.report_version,
        "approved_report_version": job.approved_report_version,
        "error": job.error,
        "evidence_count": len(job.evidence_ids),
        "budget_usage": job.budget_usage,
        "pending_change": job.pending_change,
        "run_generation": job.run_generation,
        "evidence_review": job.evidence_review,
        "excluded_evidence_ids": job.excluded_evidence_ids,
        "evidence": [item.model_dump(mode="json") for item in app.list_evidence(job)],
        "can_approve": can_approve,
        "authorization_reason": authorization_reason,
        "approval_requested_at": job.approval_requested_at,
        "approval_expires_at": job.approval_expires_at,
        "approval_overdue": job.approval_overdue,
        "approval_timeout_action": job.approval_timeout_action,
    }

@router.get("/approvals/pending")
def pending_approvals(app: ResearchApplication = Depends(get_app)):
    context = current_access_context.get(); items = []
    for candidate in app.store.list_jobs():
        candidate = app.enforce_approval_timeout(candidate)
        if candidate.status != ResearchStatus.AWAITING_APPROVAL: continue
        try:
            job, can_approve, reason = _approval_access(candidate)
        except HTTPException:
            continue
        if can_approve:
            items.append({"research_id": job.research_id, "query": job.request.query, "creator_user_id": job.request.user_id,
                "department_id": job.request.requester_department_id, "approval_stage": job.approval_stage,
                "approval_requested_at": job.approval_requested_at, "approval_expires_at": job.approval_expires_at,
                "approval_overdue": job.approval_overdue, "authorization_reason": reason})
    return items

@router.get("/jobs/{research_id}/approvals")
def approval_audit(research_id: str, app: ResearchApplication = Depends(get_app)):
    job, _, _ = _approval_access(app._required(research_id))
    return {"research_id": research_id, "approval_history": job.approval_history,
            "events": app.store.list_events(research_id)}

@router.patch("/jobs/{research_id}/plan")
def update_plan(research_id: str, patch: ResearchPlanPatch, app: ResearchApplication = Depends(get_app)):
    try:
        _owned(app._required(research_id))
        context = current_access_context.get()
        return app.update_plan(research_id, patch, actor_user_id=context.user_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="research job not found")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

@router.post("/jobs/{research_id}/approval/decisions")
async def decide_approval(research_id: str, decision: ResearchApprovalDecision, app: ResearchApplication = Depends(get_app)):
    try:
        current = app.enforce_approval_timeout(app._required(research_id))
        context = current_access_context.get()
        if decision.idempotency_key and decision.idempotency_key in current.processed_decision_keys:
            if current.request.tenant_id != context.tenant_id or (context.user_id != current.request.user_id and "admin" not in context.roles and not any(row.actor_user_id == context.user_id for row in current.approval_history)):
                raise HTTPException(status_code=403, detail="research_approval_permission_required")
            return current
        if current.status != ResearchStatus.AWAITING_APPROVAL:
            raise ValueError("job is not awaiting approval")
        _, _, authorization_reason = _approval_access(current, require_decision=True)
        job = app.decide(research_id, decision, actor_user_id=context.user_id)
        if job.approval_history:
            record = job.approval_history[-1]
            record.actor_department_id = permission_store.user_department(context.user_id, context.tenant_id) or ""
            record.actor_roles = sorted(context.roles)
            record.authorization_reason = authorization_reason
            app.store.save(job)
        if job.status == ResearchStatus.READY:
            app.start(research_id)
        return job
    except KeyError:
        raise HTTPException(status_code=404, detail="research job not found")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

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
        if (evidence := app._get_evidence(job, evidence_id)) is not None
    ]
