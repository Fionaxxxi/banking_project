import asyncio
from agent.authz import AccessContext
from agent.research.schemas import ResearchJob, ResearchRequest, ResearchStatus, ResearchEvent
from agent.research.persistence import SQLiteResearchStore, ResearchQueue
from agent.research.worker import ResearchWorker
from agent.evaluation import evaluate_research_case


def test_access_context_from_headers():
    ctx = AccessContext.from_headers({"x-user-id":"u", "x-tenant-id":"t", "x-permissions":"read,tool:web_search", "x-resource-ids":"doc-1,doc-2"})
    assert ctx.user_id == "u" and ctx.tenant_id == "t" and ctx.can("read", "doc-1") and not ctx.can("read", "doc-3")


def test_sqlite_research_store_round_trip(tmp_path):
    store = SQLiteResearchStore(str(tmp_path / "research.db"))
    job = ResearchJob(research_id="r1", request=ResearchRequest(query="test"), status=ResearchStatus.READY)
    store.save(job); assert store.get("r1").research_id == "r1"
    store.emit(ResearchEvent(event="ready", research_id="r1", status=ResearchStatus.READY))
    assert len(store.list_events("r1")) == 1


def test_queue_worker_executes_application():
    class App:
        async def run(self, research_id): return research_id
    async def main():
        queue = ResearchQueue(); worker = ResearchWorker(App(), queue); await queue.enqueue("r1"); return await asyncio.wait_for(worker.run_once(), 1)
    assert asyncio.run(main()) == "r1"


def test_evaluation_metrics_are_bounded():
    result = evaluate_research_case(plan_valid=True, task_count=2, completed_tasks=3, claim_count=0, supported_claims=0)
    assert result.task_coverage == 1 and result.citation_support == 1
