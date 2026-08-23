import asyncio
from agent.research import ResearchApplication, ResearchRequest, ResearchStatus, TaskStatus
from agent.evidence.store import EvidenceStore, CoverageGate, ClaimEvidenceVerifier
from agent.skills import get_skill_registry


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
