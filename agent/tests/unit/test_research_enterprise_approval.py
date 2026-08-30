from datetime import datetime, timedelta, timezone
import asyncio
import pytest
from fastapi import HTTPException

from agent.authz.store import PermissionStore
from agent.research import ApprovalDecision, ResearchApplication, ResearchApprovalDecision, ResearchRequest, ResearchStatus
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.api import research_routes


def test_creator_policy_and_distinct_final_approver(tmp_path):
    store = PermissionStore(str(tmp_path / "authz.sqlite3"))
    store.upsert_department("risk", "风险部")
    store.upsert_user("creator", "创建人", "risk")
    store.upsert_user("reviewer", "复核人", "risk")
    store.set_research_approval_policy("tenant-a", require_distinct_final_approver=True)

    allowed, reason = store.can_approve_research(tenant_id="tenant-a", creator_user_id="creator", creator_department_id="risk", actor_user_id="creator", stage="final_report")
    assert not allowed and reason == "distinct_final_approver_required"

    store.set_research_approver("tenant-a", "risk", "reviewer", "final_report")
    allowed, reason = store.can_approve_research(tenant_id="tenant-a", creator_user_id="creator", creator_department_id="risk", actor_user_id="reviewer", stage="final_report")
    assert allowed and reason == "delegated_approver"


def test_department_delegate_cannot_approve_another_department(tmp_path):
    store = PermissionStore(str(tmp_path / "authz.sqlite3"))
    store.set_research_approver("tenant-a", "risk", "risk-reviewer", "evidence_review")
    assert store.can_approve_research(tenant_id="tenant-a", creator_user_id="u1", creator_department_id="risk", actor_user_id="risk-reviewer", stage="evidence_review")[0]
    assert not store.can_approve_research(tenant_id="tenant-a", creator_user_id="u2", creator_department_id="finance", actor_user_id="risk-reviewer", stage="evidence_review")[0]


def test_admin_can_approve_and_tenant_delegate_is_stage_scoped(tmp_path):
    store = PermissionStore(str(tmp_path / "authz.sqlite3"))
    assert store.can_approve_research(tenant_id="t", creator_user_id="u", creator_department_id="d", actor_user_id="admin", stage="final_report", actor_roles={"admin"})[0]
    store.set_research_approver("t", "*", "planner", "plan")
    assert store.can_approve_research(tenant_id="t", creator_user_id="u", creator_department_id="d", actor_user_id="planner", stage="plan")[0]
    assert not store.can_approve_research(tenant_id="t", creator_user_id="u", creator_department_id="d", actor_user_id="planner", stage="final_report")[0]


def test_approval_timeout_wait_marks_overdue_without_auto_approval():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="LCR", require_approval=True, approval_timeout_action="wait"))
    job.approval_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    app.store.save(job)
    overdue = app.enforce_approval_timeout(app._required(job.research_id))
    assert overdue.status == ResearchStatus.AWAITING_APPROVAL
    assert overdue.approval_overdue is True
    assert overdue.approved_plan_version == 0


def test_approval_timeout_cancel_fails_closed():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="NSFR", require_approval=True, approval_timeout_action="cancel"))
    job.approval_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    app.store.save(job)
    cancelled = app.enforce_approval_timeout(app._required(job.research_id))
    assert cancelled.status == ResearchStatus.CANCELLED
    assert cancelled.error == "approval_timeout"
    assert cancelled.approval_stage is None


def test_route_enforces_distinct_final_reviewer_and_records_authorization(tmp_path, monkeypatch):
    permissions = PermissionStore(str(tmp_path / "authz.sqlite3"))
    permissions.upsert_user("creator", "创建人", "risk")
    permissions.upsert_user("reviewer", "复核人", "risk")
    permissions.set_research_approval_policy("tenant-a", require_distinct_final_approver=True)
    permissions.set_research_approver("tenant-a", "risk", "reviewer", "final_report")
    monkeypatch.setattr(research_routes, "permission_store", permissions)
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="LCR", user_id="creator", tenant_id="tenant-a", requester_department_id="risk", require_approval=False, require_report_approval=True))

    async def worker(job, task):
        item = app.evidence_store.create(job.research_id, task.task_id, "doc://lcr", "LCR 157%")
        return [item.evidence_id]
    paused = asyncio.run(app.run(job.research_id, worker=worker))
    decision = ResearchApprovalDecision(decision=ApprovalDecision.APPROVE, expected_version=paused.plan.version)

    token = current_access_context.set(AccessContext(user_id="creator", tenant_id="tenant-a", roles={"analyst"}))
    try:
        with pytest.raises(HTTPException) as denied:
            asyncio.run(research_routes.decide_approval(job.research_id, decision, app))
        assert denied.value.status_code == 403
    finally:
        current_access_context.reset(token)

    token = current_access_context.set(AccessContext(user_id="reviewer", tenant_id="tenant-a", roles={"analyst"}))
    try:
        completed = asyncio.run(research_routes.decide_approval(job.research_id, decision, app))
    finally:
        current_access_context.reset(token)
    assert completed.status == ResearchStatus.COMPLETED
    saved = app._required(job.research_id)
    assert saved.approval_history[-1].actor_user_id == "reviewer"
    assert saved.approval_history[-1].authorization_reason == "delegated_approver"


def test_approval_decision_idempotency_returns_same_transition_once():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="CET1", require_approval=True))
    decision = ResearchApprovalDecision(decision=ApprovalDecision.APPROVE, expected_version=1, idempotency_key="approve-plan-once")
    first = app.decide(job.research_id, decision, actor_user_id="u1")
    second = app.decide(job.research_id, decision, actor_user_id="u1")
    assert first.status == second.status == ResearchStatus.READY
    assert len(second.approval_history) == 1
    assert second.processed_decision_keys == ["approve-plan-once"]


def test_timeout_scanner_processes_jobs_without_page_access():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="资本", require_approval=True, approval_timeout_action="cancel"))
    job.approval_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    app.store.save(job)
    assert app.scan_approval_timeouts() == [job.research_id]
    assert app._required(job.research_id).status == ResearchStatus.CANCELLED


def test_execution_lease_allows_only_one_replica_to_run(monkeypatch):
    class Lease:
        lease_seconds = 30
        def __init__(self): self.owner = None
        async def acquire(self, _rid, worker):
            if self.owner is not None: return False
            self.owner = worker; return True
        async def heartbeat(self, _rid, worker): return self.owner == worker
        async def release(self, _rid, worker):
            if self.owner == worker: self.owner = None
    lease = Lease()
    app1 = ResearchApplication(lease_manager=lease)
    job = app1.create(ResearchRequest(query="LCR", require_approval=False))
    app2 = ResearchApplication(store=app1.store, lease_manager=lease)
    calls = []
    async def fake_run(research_id):
        calls.append(research_id); await asyncio.sleep(0.03); return app1._required(research_id)
    monkeypatch.setattr(app1, "run", fake_run); monkeypatch.setattr(app2, "run", fake_run)
    async def race():
        await asyncio.gather(app1._run_with_lease(job.research_id), app2._run_with_lease(job.research_id))
    asyncio.run(race())
    assert calls == [job.research_id]
