import os
import uuid

import pytest

from agent.research.production import PostgresResearchStore, ResearchVersionConflict
from agent.research.schemas import ResearchEvent, ResearchJob, ResearchRequest, ResearchStatus


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_DSN"), reason="TEST_POSTGRES_DSN is not configured")
def test_postgres_research_store_contract():
    store = PostgresResearchStore(os.environ["TEST_POSTGRES_DSN"])
    research_id = f"integration-{uuid.uuid4()}"
    job = ResearchJob(research_id=research_id, request=ResearchRequest(query="LCR", tenant_id="test"))
    try:
        store.save(job, outbox_event="research_job_ready")
        assert job.version == 1
        stale = store.get(research_id)
        current = store.get(research_id)
        current.status = ResearchStatus.READY
        store.save(current, outbox_event="research_job_ready")
        with pytest.raises(ResearchVersionConflict):
            store.save(stale)

        event = ResearchEvent(event="integration_test", research_id=research_id, status=ResearchStatus.READY)
        store.emit(event)
        assert store.list_events(research_id)[-1].event == "integration_test"

        checkpoint_id = store.checkpoint(current)
        restored = store.restore(checkpoint_id)
        assert restored is not None
        assert restored.research_id == research_id
        assert research_id in {item.research_id for item in store.list_recoverable()}
        assert research_id in {item.research_id for item in store.list_jobs()}
        outbox = [row for row in store.claim_outbox("integration-test") if row["research_id"] == research_id]
        assert len(outbox) == 2
        store.mark_outbox_published(outbox[0]["id"])
        store.release_outbox(outbox[1]["id"])
        reclaimed = store.claim_outbox("integration-test-2", lease_seconds=0)
        assert outbox[1]["id"] in {row["id"] for row in reclaimed}
    finally:
        with store._connect() as conn, conn.cursor() as cur:
            cur.execute("delete from research_outbox where research_id=%s", (research_id,))
            cur.execute("delete from research_jobs where id=%s", (research_id,))


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_DSN"), reason="TEST_POSTGRES_DSN is not configured")
def test_outbox_claim_is_fair_across_tenants_and_priority_aware():
    store = PostgresResearchStore(os.environ["TEST_POSTGRES_DSN"])
    prefix = f"fair-{uuid.uuid4()}"
    ids = []
    try:
        for tenant, priority in (("tenant-a", 1), ("tenant-a", 9), ("tenant-b", 4), ("tenant-b", 6)):
            research_id = f"{prefix}-{len(ids)}"
            ids.append(research_id)
            job = ResearchJob(
                research_id=research_id,
                request=ResearchRequest(query="LCR", tenant_id=tenant, priority=priority),
                status=ResearchStatus.READY,
            )
            store.save(job, outbox_event="research_job_ready")
        claimed = store.claim_outbox("fairness-test", limit=10, research_id=None, max_per_tenant=1)
        selected = [row for row in claimed if row["research_id"] in ids]
        assert len(selected) == 2
        selected_jobs = [store.get(row["research_id"]) for row in selected]
        assert {job.request.tenant_id for job in selected_jobs} == {"tenant-a", "tenant-b"}
        assert {job.request.priority for job in selected_jobs} == {9, 6}
    finally:
        with store._connect() as conn, conn.cursor() as cur:
            cur.execute("delete from research_outbox where research_id = any(%s)", (ids,))
            cur.execute("delete from research_jobs where id = any(%s)", (ids,))
