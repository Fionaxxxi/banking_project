import asyncio
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import JSONResponse, StreamingResponse
from agent.research import (ResearchApplication, ResearchApprovalDecision,
                            ResearchPlanPatch, ResearchRequest, ResearchStatus,
                            get_research_application)
from agent.authz.context import current_access_context
from agent.authz.store import permission_store
from agent.research.exporter import export_report
from pydantic import BaseModel, ConfigDict, Field
from agent.knowledge.models import SourceSelection, SourceRef
from agent.research.resources import ResourceBudget

router = APIRouter(prefix="/research", tags=["research"])


def _private(job):
    return any(s.source_scope != 'enterprise' for s in [*job.request.knowledge_sources, *job.pending_knowledge_sources])

def get_app() -> ResearchApplication:
    return get_research_application()


class ScopeProposal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source_selection: SourceSelection
    resource_budget: ResourceBudget
    expected_version: int = Field(ge=1)


@router.post('/jobs/{research_id}/scope-proposal')
def propose_scope(research_id:str,body:ScopeProposal,app:ResearchApplication=Depends(get_app)):
    import os
    if os.getenv('KNOWLEDGE_RESEARCH_V5_ENABLED','false').lower()!='true':raise HTTPException(503,'research_v5_disabled')
    job=_owned(app._required(research_id));ctx=current_access_context.get()
    if ctx.user_id!=job.request.user_id:raise HTTPException(404,'research job not found')
    if job.status not in {ResearchStatus.AWAITING_APPROVAL,ResearchStatus.PAUSED} or job.approval_stage == 'plan' or not job.plan or job.plan.version!=body.expected_version:
        raise HTTPException(409,'research_scope_version_conflict')
    from agent.knowledge.runtime import catalog
    sources=[SourceRef.model_validate(s) for s in catalog().authorize(ctx,body.source_selection)]
    old={s.document_version_id for s in job.request.knowledge_sources}
    if not old <= {s.document_version_id for s in sources}:raise HTTPException(409,'scope_proposal_must_preserve_approved_sources')
    if not sources:raise HTTPException(409,'no_authorized_sources')
    job.pending_knowledge_sources=sources
    job.pending_resource_budget=body.resource_budget
    app._request_scope_approval(job,[],job.budget_usage.approved_searches,[t.task_id for t in job.plan.tasks if t.status.value in {'pending','ready'}])
    if _private(job):
        job.request.require_evidence_approval=True;job.request.require_report_approval=True
    app.store.save(job)
    return job

def _current_sources(job):
    from agent.knowledge.runtime import enabled,catalog
    if enabled():
        if not job.request.knowledge_sources:raise HTTPException(409,'source_unverified')
        catalog().validate_sources(current_access_context.get(),[s.model_dump() for s in job.request.knowledge_sources])


def _owned(job):
    context = current_access_context.get()
    if job.request.tenant_id != context.tenant_id or (job.request.user_id != context.user_id and (_private(job) or "admin" not in context.roles)):
        raise HTTPException(status_code=404, detail="research job not found")
    _current_sources(job)
    return job

def _approval_access(job, *, require_decision: bool = False):
    context = current_access_context.get()
    if job.request.tenant_id != context.tenant_id:
        raise HTTPException(status_code=404, detail="research job not found")
    if _private(job):
        if context.user_id != job.request.user_id:
            raise HTTPException(404, 'research job not found')
        _current_sources(job)
        return job, True, 'private_owner_only'
    _current_sources(job)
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
    from agent.knowledge.runtime import enabled,catalog
    from agent.knowledge.models import SourceSelection,SourceRef
    sources=[]
    if enabled():
        selection=request.source_selection or SourceSelection()
        import os
        if os.getenv('KNOWLEDGE_RESEARCH_V5_ENABLED','false').lower()=='true' and any(s.lower() not in {'local','enterprise','private','mixed'} for s in request.source_scope):
            raise HTTPException(409,'source_bound_research_requires_local_scope')
        if selection.mode!='enterprise_only' and os.getenv('KNOWLEDGE_RESEARCH_V5_ENABLED','false').lower()!='true':raise HTTPException(409,'private_research_not_enabled')
        sources=[SourceRef.model_validate(s) for s in catalog().authorize(context,selection)]
        if not sources:raise HTTPException(409,'no_authorized_sources')
    policy = permission_store.research_approval_policy(context.tenant_id)
    request = request.model_copy(update={"user_id": context.user_id, "tenant_id": context.tenant_id, "knowledge_sources": sources,
        "requester_department_id": permission_store.user_department(context.user_id, context.tenant_id) or "",
        "requester_roles": sorted(context.roles),
        "approval_timeout_seconds": policy["timeout_seconds"], "approval_timeout_action": policy["timeout_action"]})
    if any(s.source_scope != 'enterprise' for s in sources):
        if any(s.lower() not in {'local','enterprise','private','mixed'} for s in request.source_scope):
            raise HTTPException(409,'private_external_research_forbidden')
        request = request.model_copy(update={'require_approval':True,'require_evidence_approval':True,'require_report_approval':True,'source_scope':['local']})
    job = app.create(request)
    if enabled():
        catalog().record_artifact(context,job.research_id,[s.model_dump() for s in sources],kind='research_plan')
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
        import os
        if current.approval_stage=='final_report' and os.getenv('KNOWLEDGE_RESEARCH_V5_ENABLED','false').lower()=='true':
            raise HTTPException(409,'versioned_report_decision_required')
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
        "resource_budget": job.request.resource_budget,
        "knowledge_sources": job.request.knowledge_sources,
        "resource_usage": job.resource_usage,
        "pending_resource_budget": job.pending_resource_budget,
        "pending_knowledge_sources": job.pending_knowledge_sources,
        "claim_verification": job.claim_verification,
        "vision_observations": job.vision_observations,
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
        _current_sources(current)
        if decision.idempotency_key and decision.idempotency_key in current.processed_decision_keys:
            if _private(current) and context.user_id != current.request.user_id:
                raise HTTPException(404,'research job not found')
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
    except ValueError as exc: raise HTTPException(status_code=409, detail=str(exc))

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
            _owned(app._required(research_id))
            events = app.store.list_events(research_id)
            while position < len(events):
                _current_sources(job)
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
    def content():
        _owned(app._required(research_id))
        yield exported.content
    return StreamingResponse(
        content(),
        media_type=exported.media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff",'Cache-Control':'private, no-store'},
    )

@router.get("/jobs/{research_id}/evidence")
def job_evidence(research_id: str, app: ResearchApplication = Depends(get_app)):
    job = _owned(app._required(research_id))
    return [
        evidence.model_dump(mode="json")
        for evidence_id in job.evidence_ids
        if (evidence := app._get_evidence(job, evidence_id)) is not None
    ]
