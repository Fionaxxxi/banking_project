import asyncio
import os
import uuid

import pytest

from agent.research.dispatcher import ResearchDispatcher
from agent.research.production import PostgresResearchStore, RedisResearchStreamQueue
from agent.research.schemas import ResearchJob, ResearchRequest, ResearchStatus
from agent.research.worker import ResearchWorker


pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES_DSN") or not os.getenv("TEST_REDIS_URL"),
    reason="TEST_POSTGRES_DSN and TEST_REDIS_URL are required",
)


class CompletingApplication:
    worker_id = "integration-worker"

    def __init__(self, store):
        self.store = store

    async def _run_with_lease(self, research_id):
        job = self.store.get(research_id)
        job.status = ResearchStatus.COMPLETED
        self.store.save(job)
        return job


def test_outbox_to_redis_stream_to_worker_ack():
    async def scenario():
        suffix = uuid.uuid4().hex
        research_id = f"distributed-{suffix}"
        stream = f"research:test:{suffix}"
        group = f"workers:{suffix}"
        store = PostgresResearchStore(os.environ["TEST_POSTGRES_DSN"])
        queue = RedisResearchStreamQueue(os.environ["TEST_REDIS_URL"], stream=stream, group=group)
        await queue.ensure_group()
        job = ResearchJob(research_id=research_id, request=ResearchRequest(query="LCR"), status=ResearchStatus.READY)
        try:
            store.save(job, outbox_event="research_job_ready")
            dispatcher = ResearchDispatcher(store, queue, dispatcher_id=f"dispatcher-{suffix}", research_id_filter=research_id)
            assert await dispatcher.dispatch_once() == 1
            assert await ResearchWorker(CompletingApplication(store), queue).process_once()
            assert store.get(research_id).status == ResearchStatus.COMPLETED
            pending = await queue.redis.xpending(stream, group)
            assert pending["pending"] == 0

            dead_queue = RedisResearchStreamQueue(
                os.environ["TEST_REDIS_URL"], stream=stream, group=group, max_retries=0
            )
            await dead_queue.enqueue(research_id)
            failed = await dead_queue.acquire("failing-worker", block_ms=100)
            assert failed is not None
            message_id, fields = failed
            assert not await dead_queue.retry_or_dead_letter(message_id, fields, "forced failure")
            assert await dead_queue.redis.xlen(dead_queue.dead_letter_stream) == 1
        finally:
            await queue.redis.delete(stream, queue.dead_letter_stream)
            await queue.redis.aclose()
            with store._connect() as conn, conn.cursor() as cur:
                cur.execute("delete from research_outbox where research_id=%s", (research_id,))
                cur.execute("delete from research_jobs where id=%s", (research_id,))

    asyncio.run(scenario())
