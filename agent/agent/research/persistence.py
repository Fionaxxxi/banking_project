from __future__ import annotations
import json, sqlite3, threading
from .schemas import ResearchJob, ResearchEvent


class ResearchRepository:
    """Persistence contract usable by PostgreSQL/Redis adapters and local SQLite."""
    def save(self, job: ResearchJob, *, outbox_event: str | None = None) -> ResearchJob: raise NotImplementedError
    def get(self, research_id: str) -> ResearchJob | None: raise NotImplementedError
    def emit(self, event: ResearchEvent) -> None: raise NotImplementedError
    def list_events(self, research_id: str) -> list[ResearchEvent]: raise NotImplementedError
    def checkpoint(self, job: ResearchJob) -> str: raise NotImplementedError
    def restore(self, checkpoint_id: str) -> ResearchJob | None: raise NotImplementedError
    def list_recoverable(self) -> list[ResearchJob]: raise NotImplementedError
    def list_jobs(self) -> list[ResearchJob]: raise NotImplementedError


class SQLiteResearchStore(ResearchRepository):
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False); self.lock = threading.RLock()
        self.db.execute("create table if not exists research_jobs(id text primary key, payload text not null)")
        self.db.execute("create table if not exists research_events(id integer primary key autoincrement, research_id text, payload text not null)"); self.db.commit()
        self.db.execute("create table if not exists research_checkpoints(id text primary key, research_id text not null, payload text not null)"); self.db.commit()
    def save(self, job, *, outbox_event: str | None = None):
        with self.lock:
            job.version += 1; self.db.execute("insert or replace into research_jobs values (?, ?)", (job.research_id, job.model_dump_json())); self.db.commit(); return job
    def get(self, research_id):
        row = self.db.execute("select payload from research_jobs where id=?", (research_id,)).fetchone(); return ResearchJob.model_validate_json(row[0]) if row else None
    def emit(self, event):
        with self.lock: self.db.execute("insert into research_events(research_id,payload) values (?,?)", (event.research_id, event.model_dump_json())); self.db.commit()
    def list_events(self, research_id):
        return [ResearchEvent.model_validate_json(row[0]) for row in self.db.execute("select payload from research_events where research_id=? order by id", (research_id,)).fetchall()]
    def checkpoint(self, job):
        checkpoint_id = f"{job.research_id}:v{job.version}"
        with self.lock:
            self.db.execute("insert or replace into research_checkpoints values (?,?,?)", (checkpoint_id, job.research_id, job.model_dump_json()))
            self.db.commit()
        return checkpoint_id
    def restore(self, checkpoint_id):
        row = self.db.execute("select payload from research_checkpoints where id=?", (checkpoint_id,)).fetchone()
        return ResearchJob.model_validate_json(row[0]) if row else None
    def list_recoverable(self):
        rows = self.db.execute("select payload from research_jobs").fetchall()
        return [job for (payload,) in rows if (job := ResearchJob.model_validate_json(payload)).status in {"ready", "researching"}]
    def list_jobs(self):
        return [ResearchJob.model_validate_json(payload) for (payload,) in self.db.execute("select payload from research_jobs").fetchall()]


class ResearchQueue:
    def __init__(self): self._queue: asyncio.Queue[str] | None = None
    def _get(self):
        import asyncio
        if self._queue is None: self._queue = asyncio.Queue()
        return self._queue
    async def enqueue(self, research_id: str): await self._get().put(research_id)
    async def acquire(self) -> str: return await self._get().get()
    def done(self): self._get().task_done()
