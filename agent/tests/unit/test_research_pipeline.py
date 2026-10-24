import asyncio
import pytest
from agent.research import (ApprovalDecision, ResearchApplication,
                            ResearchApprovalDecision, ResearchPlanPatch,
                            ResearchRequest, ResearchStatus, TaskStatus)
from agent.evidence.store import EvidenceStore, CoverageGate, ClaimEvidenceVerifier
from agent.skills import get_skill_registry
from agent.research.exporter import export_report


def test_research_plan_approval_and_run_with_checkpoint():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="收入趋势;利润趋势", require_approval=True))
    assert job.status == ResearchStatus.AWAITING_APPROVAL
    app.approve(job.research_id)

    async def worker(job, task):
        item = app.evidence_store.create(job.research_id, task.task_id, f"doc://{task.task_id}", "evidence")
        return [item.evidence_id]

    done = asyncio.run(app.run(job.research_id, worker=worker))
    assert done.status == ResearchStatus.COMPLETED
    assert done.checkpoint_id
    assert len(done.evidence_ids) == 2
    assert "[证据 " in done.report
    assert "来源：doc://" in done.report


def test_evidence_gates_and_builtin_skills():
    store = EvidenceStore()
    item = store.create("r1", "task-1", "doc://1", "fact")
    ok, missing = CoverageGate().evaluate([type("Task", (), {"task_id": "task-1", "critical": True})()], [item])
    assert ok and not missing
    valid, missing_claims = ClaimEvidenceVerifier().verify([{"claim": "fact", "evidence_ids": [item.evidence_id]}], [item])
    assert valid and not missing_claims
    assert {skill.name for skill in get_skill_registry().list()} == {"document_summary", "multi_entity_comparison", "technology_selection"}


def test_plan_can_be_revised_then_approved_with_an_audit_trail():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="收入趋势", require_approval=True))
    assert job.plan.version == 1

    revised = app.decide(
        job.research_id,
        ResearchApprovalDecision(
            decision=ApprovalDecision.REVISE,
            expected_version=1,
            comment="增加利润分析",
            plan_patch=ResearchPlanPatch(
                expected_version=1,
                objective="收入与利润趋势",
                tasks=[
                    job.plan.tasks[0],
                    job.plan.tasks[0].model_copy(update={"task_id": "task-2", "question": "利润趋势"}),
                ],
            ),
        ),
        actor_user_id="user-a",
    )
    assert revised.status == ResearchStatus.AWAITING_APPROVAL
    assert revised.plan.version == 2
    assert len(revised.plan.tasks) == 2
    assert revised.approval_history[-1].decision == ApprovalDecision.REVISE

    approved = app.decide(
        job.research_id,
        ResearchApprovalDecision(decision=ApprovalDecision.APPROVE, expected_version=2),
        actor_user_id="user-a",
    )
    assert approved.status == ResearchStatus.READY
    assert approved.approved_plan_version == 2
    assert approved.approval_history[-1].decision == ApprovalDecision.APPROVE


def test_plan_version_conflict_and_rejection_are_controlled():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="资本充足率", require_approval=True))
    with pytest.raises(ValueError, match="plan_version_conflict"):
        app.update_plan(job.research_id, ResearchPlanPatch(expected_version=99, objective="错误版本"), actor_user_id="user-a")

    rejected = app.decide(
        job.research_id,
        ResearchApprovalDecision(decision=ApprovalDecision.REJECT, expected_version=1, comment="不再研究"),
        actor_user_id="user-a",
    )
    assert rejected.status == ResearchStatus.CANCELLED
    assert rejected.approval_history[-1].comment == "不再研究"


def test_replan_stays_paused_and_does_not_run_tools():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="收入", require_approval=True))
    replanned = app.decide(
        job.research_id,
        ResearchApprovalDecision(
            decision=ApprovalDecision.REPLAN,
            expected_version=1,
            replan_query="收入;利润;现金流",
        ),
        actor_user_id="user-a",
    )
    assert replanned.status == ResearchStatus.AWAITING_APPROVAL
    assert replanned.plan.version == 2
    assert len(replanned.plan.tasks) == 3
    assert replanned.evidence_ids == []


def test_budget_expansion_requires_scope_approval_before_worker_runs():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="资本充足率", require_approval=True))
    job = app.update_plan(job.research_id, ResearchPlanPatch(expected_version=1, max_total_searches=2), actor_user_id="u1")
    app.approve(job.research_id, actor_user_id="u1", expected_version=2)
    calls = []

    async def worker(_job, _task):
        calls.append(1)
        return []

    paused = asyncio.run(app.run(job.research_id, worker=worker))
    assert paused.status == ResearchStatus.AWAITING_APPROVAL
    assert paused.approval_stage.value == "scope_change"
    assert paused.pending_change.requested_budget == 3
    assert calls == []

    resumed = app.decide(
        job.research_id,
        ResearchApprovalDecision(decision=ApprovalDecision.APPROVE, expected_version=2),
        actor_user_id="u1",
    )
    assert resumed.status == ResearchStatus.READY
    assert resumed.budget_usage.approved_searches == 3


def test_continue_with_gaps_finishes_without_exceeding_budget():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="LCR", require_approval=True))
    job = app.update_plan(job.research_id, ResearchPlanPatch(expected_version=1, max_total_searches=1), actor_user_id="u1")
    app.approve(job.research_id, actor_user_id="u1", expected_version=2)
    asyncio.run(app.run(job.research_id, worker=lambda *_: None))
    ready = app.decide(
        job.research_id,
        ResearchApprovalDecision(decision=ApprovalDecision.CONTINUE_WITH_GAPS, expected_version=2),
        actor_user_id="u1",
    )
    done = asyncio.run(app.run(ready.research_id, worker=lambda *_: None))
    assert done.status == ResearchStatus.COMPLETED
    assert done.budget_usage.consumed_searches == 0


def test_persistent_checkpoint_survives_store_recreation(tmp_path):
    from agent.research.persistence import SQLiteResearchStore

    path = str(tmp_path / "research.sqlite3")
    first = SQLiteResearchStore(path)
    app = ResearchApplication(store=first)
    job = app.create(ResearchRequest(query="NSFR", require_approval=True))
    app.approve(job.research_id, expected_version=1)
    saved = app._required(job.research_id)
    saved.status = ResearchStatus.RESEARCHING
    saved.plan.tasks[0].status = TaskStatus.RUNNING
    saved.checkpoint_id = first.checkpoint(saved)
    first.save(saved)

    second = SQLiteResearchStore(path)
    restored = second.restore(saved.checkpoint_id)
    assert restored.research_id == job.research_id
    assert second.get(job.research_id).status == ResearchStatus.RESEARCHING

    recovered_app = ResearchApplication(store=second)
    started = []
    recovered_app.start = lambda research_id: started.append(research_id) or recovered_app._required(research_id)
    assert recovered_app.recover_pending() == [job.research_id]
    assert started == [job.research_id]
    latest = second.get(job.research_id)
    assert latest.status == ResearchStatus.READY
    assert latest.plan.tasks[0].status == TaskStatus.PENDING


def test_evidence_and_final_report_require_separate_approval_and_gate_export():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="LCR", require_approval=False, require_evidence_approval=True, require_report_approval=True))

    async def worker(job, task):
        first = app.evidence_store.create(job.research_id, task.task_id, "doc://keep", "LCR 为 157%")
        second = app.evidence_store.create(job.research_id, task.task_id, "doc://exclude", "待排除的低质量证据")
        return [first.evidence_id, second.evidence_id]

    evidence_pause = asyncio.run(app.run(job.research_id, worker=worker))
    assert evidence_pause.approval_stage.value == "evidence_review"
    excluded = evidence_pause.evidence_ids[1]
    ready = app.decide(job.research_id, ResearchApprovalDecision(decision=ApprovalDecision.APPROVE, expected_version=1, excluded_evidence_ids=[excluded]), actor_user_id="u1")
    assert excluded not in ready.evidence_ids

    report_pause = asyncio.run(app.run(job.research_id, worker=worker))
    assert report_pause.approval_stage.value == "final_report"
    assert "待排除" not in report_pause.draft_report
    with pytest.raises(ValueError, match="not complete"):
        export_report(report_pause, "markdown")

    completed = app.decide(job.research_id, ResearchApprovalDecision(decision=ApprovalDecision.APPROVE, expected_version=1), actor_user_id="u1")
    assert completed.status == ResearchStatus.COMPLETED
    assert completed.approved_report_version == completed.report_version
    assert export_report(completed, "markdown").content


def test_evidence_review_detects_structured_claim_conflicts():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="NSFR", require_approval=False, require_evidence_approval=True))

    async def worker(job, task):
        one = app.evidence_store.create(job.research_id, task.task_id, "doc://a", "NSFR 126%", metadata={"claim_key": "NSFR", "claim_value": "126%"})
        two = app.evidence_store.create(job.research_id, task.task_id, "doc://b", "NSFR 124%", metadata={"claim_key": "NSFR", "claim_value": "124%"})
        return [one.evidence_id, two.evidence_id]

    paused = asyncio.run(app.run(job.research_id, worker=worker))
    assert paused.evidence_review.conflicts[0].claim_key == "NSFR"
    assert paused.evidence_review.conflicts[0].values == ["124%", "126%"]


def test_report_feedback_versions_draft_and_selected_section_can_rerun():
    app = ResearchApplication()
    job = app.create(ResearchRequest(query="收入;利润", require_approval=False, require_report_approval=True))
    calls = []

    async def worker(job, task):
        calls.append(task.task_id)
        item = app.evidence_store.create(job.research_id, task.task_id, f"doc://{task.task_id}/{len(calls)}", task.question)
        return [item.evidence_id]

    paused = asyncio.run(app.run(job.research_id, worker=worker))
    original_version = paused.report_version
    revised = app.decide(job.research_id, ResearchApprovalDecision(decision=ApprovalDecision.REVISE, expected_version=1, section_feedback={"task-1": "突出同比变化"}), actor_user_id="u1")
    assert revised.status == ResearchStatus.READY
    revised = asyncio.run(app.run(job.research_id, worker=worker))
    assert revised.approval_stage.value == "final_report"
    assert revised.report_version == original_version + 1
    assert revised.section_feedback["task-1"] == "突出同比变化"
    assert revised.draft_report

    ready = app.decide(job.research_id, ResearchApprovalDecision(decision=ApprovalDecision.REVISE, expected_version=1, rerun_task_ids=["task-1"]), actor_user_id="u1")
    assert ready.status == ResearchStatus.READY
    assert ready.plan.tasks[0].status == TaskStatus.PENDING
    assert ready.plan.tasks[1].status == TaskStatus.SUCCEEDED
    before = list(calls)
    again = asyncio.run(app.run(job.research_id, worker=worker))
    assert again.approval_stage.value == "final_report"
    assert calls[len(before):] == ["task-1"]


def test_persisted_evidence_payload_restores_after_application_recreation(tmp_path):
    from agent.research.persistence import SQLiteResearchStore
    path = str(tmp_path / "approval.sqlite3")
    app = ResearchApplication(store=SQLiteResearchStore(path))
    job = app.create(ResearchRequest(query="资本充足率", require_approval=False, require_evidence_approval=True))

    async def worker(job, task):
        item = app.evidence_store.create(job.research_id, task.task_id, "doc://capital", "资本充足率证据")
        return [item.evidence_id]

    paused = asyncio.run(app.run(job.research_id, worker=worker))
    restored_app = ResearchApplication(store=SQLiteResearchStore(path))
    restored = restored_app._required(paused.research_id)
    assert restored_app.list_evidence(restored)[0].excerpt == "资本充足率证据"
