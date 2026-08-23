from __future__ import annotations
import asyncio
from .persistence import ResearchQueue


class ResearchWorker:
    def __init__(self, application, queue: ResearchQueue | None = None): self.application = application; self.queue = queue or ResearchQueue(); self._running = False
    async def run_once(self):
        research_id = await self.queue.acquire()
        try: return await self.application.run(research_id)
        finally: self.queue.done()
    async def serve(self):
        self._running = True
        while self._running: await self.run_once()
    def stop(self): self._running = False
