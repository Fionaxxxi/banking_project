from __future__ import annotations

import asyncio
import logging
import os
import signal

from .application import get_research_application
from .production import RedisResearchStreamQueue
from .schemas import ResearchStatus
from .governance import classify_failure

logger = logging.getLogger(__name__)


class ResearchWorker:
    def __init__(self, application, queue: RedisResearchStreamQueue):
        self.application = application
        self.queue = queue
        self.consumer_id = getattr(application, "worker_id", "research-worker")

    async def process_once(self) -> bool:
        await self.queue.heartbeat_worker(self.consumer_id)
        message = await self.queue.acquire(self.consumer_id)
        if message is None:
            return False
        message_id, fields = message
        research_id = fields.get("research_id", "")
        try:
            job = self.application.store.get(research_id)
            if job is None or job.status not in {ResearchStatus.READY, ResearchStatus.RESEARCHING}:
                await self.queue.ack(message_id)
                return True
            await self.application._run_with_lease(research_id)
            await self.queue.ack(message_id)
        except Exception as exc:
            retrying = await self.queue.retry_or_dead_letter(message_id, fields, str(exc))
            logger.exception("Research job %s failed; category=%s retrying=%s", research_id, classify_failure(exc), retrying)
        return True

    async def run_once(self):
        """Compatibility path for the local in-memory queue used by unit/dev mode."""
        if hasattr(self.queue, "heartbeat_worker"):
            return await self.process_once()
        research_id = await self.queue.acquire()
        try:
            return await self.application.run(research_id)
        finally:
            self.queue.done()

    async def run(self, stop: asyncio.Event) -> None:
        await self.queue.ensure_group()
        while not stop.is_set():
            await self.process_once()


async def main() -> None:
    application = get_research_application()
    redis_url = os.environ.get("REDIS_URL", "")
    if not redis_url:
        raise RuntimeError("REDIS_URL is required")
    worker = ResearchWorker(application, RedisResearchStreamQueue(redis_url))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await worker.run(stop)


if __name__ == "__main__":
    asyncio.run(main())
