from __future__ import annotations
import asyncio, json
from .persistence import ResearchRepository
from .schemas import ResearchJob, ResearchEvent


class PostgresResearchStore(ResearchRepository):
    """PostgreSQL adapter. Requires psycopg at runtime and uses optimistic locking."""
    def __init__(self, dsn: str):
        try:
            import psycopg
        except ImportError as exc: raise RuntimeError("Install psycopg[binary] for PostgreSQL production mode") from exc
        self.conn = psycopg.connect(dsn, autocommit=True)
        with self.conn.cursor() as cur:
            cur.execute("create table if not exists research_jobs (id text primary key, version integer not null, payload jsonb not null)")
            cur.execute("create table if not exists research_events (id bigserial primary key, research_id text not null, payload jsonb not null)")
    def save(self, job):
        payload = json.loads(job.model_dump_json()); expected = job.version; job.version += 1
        with self.conn.transaction():
            with self.conn.cursor() as cur:
                cur.execute("update research_jobs set version=%s,payload=%s where id=%s and version=%s", (job.version, json.dumps(payload), job.research_id, expected))
                if cur.rowcount == 0:
                    cur.execute("insert into research_jobs(id,version,payload) values(%s,%s,%s) on conflict do nothing", (job.research_id, job.version, json.dumps(payload)))
        return job
    def get(self, research_id):
        with self.conn.cursor() as cur:
            cur.execute("select payload from research_jobs where id=%s", (research_id,)); row = cur.fetchone()
        return ResearchJob.model_validate(row[0]) if row else None
    def emit(self, event):
        with self.conn.cursor() as cur: cur.execute("insert into research_events(research_id,payload) values(%s,%s)", (event.research_id, json.dumps(json.loads(event.model_dump_json()))))


class RedisResearchQueue:
    """Redis queue with lease semantics. Requires redis-py in production."""
    def __init__(self, url: str, *, queue_name: str = "research:jobs", lease_seconds: int = 60):
        try:
            import redis.asyncio as redis
        except ImportError as exc: raise RuntimeError("Install redis for Redis production mode") from exc
        self.redis = redis.from_url(url, decode_responses=True); self.queue_name = queue_name; self.lease_seconds = lease_seconds
    async def enqueue(self, research_id: str): await self.redis.rpush(self.queue_name, research_id)
    async def acquire(self, worker_id: str) -> str | None:
        item = await self.redis.blpop(self.queue_name, timeout=1)
        if not item: return None
        research_id = item[1]; await self.redis.set(f"{self.queue_name}:lease:{research_id}", worker_id, ex=self.lease_seconds, nx=True); return research_id
    async def heartbeat(self, research_id: str, worker_id: str) -> bool:
        key = f"{self.queue_name}:lease:{research_id}"; owner = await self.redis.get(key)
        if owner != worker_id: return False
        await self.redis.expire(key, self.lease_seconds); return True
    async def release(self, research_id: str, worker_id: str):
        key = f"{self.queue_name}:lease:{research_id}"; owner = await self.redis.get(key)
        if owner == worker_id: await self.redis.delete(key)
    async def cancel(self, research_id: str): await self.redis.set(f"{self.queue_name}:cancel:{research_id}", "1", ex=3600)
    async def is_cancelled(self, research_id: str) -> bool: return bool(await self.redis.exists(f"{self.queue_name}:cancel:{research_id}"))


class RedisResearchLease:
    """Atomic per-job lease preventing duplicate execution across Agent replicas."""
    def __init__(self, url: str, *, prefix: str = "research:execution", lease_seconds: int = 120):
        import redis.asyncio as redis
        self.redis = redis.from_url(url, decode_responses=True)
        self.prefix = prefix; self.lease_seconds = lease_seconds
    def _key(self, research_id: str) -> str: return f"{self.prefix}:{research_id}"
    async def acquire(self, research_id: str, worker_id: str) -> bool:
        return bool(await self.redis.set(self._key(research_id), worker_id, ex=self.lease_seconds, nx=True))
    async def heartbeat(self, research_id: str, worker_id: str) -> bool:
        script = "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('EXPIRE',KEYS[1],ARGV[2]) else return 0 end"
        return bool(await self.redis.eval(script, 1, self._key(research_id), worker_id, self.lease_seconds))
    async def release(self, research_id: str, worker_id: str) -> bool:
        script = "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) else return 0 end"
        return bool(await self.redis.eval(script, 1, self._key(research_id), worker_id))
