"""Real Redis redelivery and restored-DB worker fencing, isolated from consumers."""
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
for folder in ('agent','data-persistence','toolset','data-pipeline'):sys.path.insert(0,str(ROOT/folder))
from psycopg.conninfo import make_conninfo
from agent.jobs.store import PostgresJobStore,JobVersionConflict
from agent.jobs.models import JobCreate
from agent.jobs.queue import RedisJobQueue

checks=[]
def mark(name,passed):
    checks.append({'name':name,'passed':bool(passed)});assert passed,name

async def main():
    suffix=uuid4().hex;stream='m6-isolated:'+suffix
    queue=RedisJobQueue(os.environ['REDIS_URL'],stream=stream,group='m6-workers')
    store=PostgresJobStore(make_conninfo(os.environ['DATABASE_URL'],dbname='m6_restore_20261023'))
    try:
        request=JobCreate(tenant_id='m6-isolated',job_type='m6-drill',idempotency_key=suffix)
        job,created=store.create(request)
        replay,created_again=store.create(request)
        mark('postgres-idempotent-create',created and not created_again and replay.id==job.id)
        first=store.start(job.id,'m6-worker-dead')
        mark('postgres-worker-exclusive-claim',first is not None and store.start(job.id,'m6-worker-contender') is None)
        message=await queue.enqueue(job.id)
        received=await queue.read('m6-dead',block_ms=20)
        mark('redis-message-delivered',received[0][1][0][0]==message)
        # Simulate an idle crashed consumer without waiting five wall-clock minutes.
        await queue.redis.xclaim(stream,queue.group,'m6-dead',0,[message],idle=301000)
        redelivered=await queue.read('m6-survivor',block_ms=20)
        mark('redis-pending-message-reclaimed',redelivered[0][1][0][0]==message)
        with store._connect() as conn,conn.cursor() as cur:
            cur.execute("UPDATE platform_jobs SET updated_at=NOW()-INTERVAL '6 minutes' WHERE id=%s",(job.id,))
        store.recover_stale_jobs()
        recovered=store.start(job.id,'m6-worker-survivor')
        mark('expired-worker-job-recovered',recovered is not None and recovered.version>first.version)
        try:
            store.finish(job.id,{'stale':True},expected_version=first.version,worker_id='m6-worker-dead')
            fenced=False
        except JobVersionConflict:fenced=True
        mark('stale-worker-cannot-publish',fenced)
        store.finish(job.id,{'recovered':True},expected_version=recovered.version,worker_id='m6-worker-survivor')
        mark('recovered-worker-completes-once',store.get(job.id).result=={'recovered':True} and store.start(job.id,'duplicate') is None)
        await queue.ack(message)
        mark('redis-replayed-message-acknowledged',await queue.redis.xlen(stream)==0)
        await queue.enqueue(job.id)
        await queue.read('m6-survivor',block_ms=20)
        mark('completed-job-redelivery-has-no-second-execution',store.start(job.id,'duplicate') is None)
    finally:
        await queue.redis.delete(stream,stream+':metrics')
        mark('isolated-redis-resources-reclaimed',not await queue.redis.exists(stream))
        await queue.redis.aclose()

if __name__=='__main__':
    try:asyncio.run(main())
    finally:
        protocol=ROOT/'datasets/m6_acceptance/frozen_protocol.json'
        result={'passed':len(checks)>=10 and all(c['passed'] for c in checks),'checks':checks,
            'protocol_sha256':hashlib.sha256(protocol.read_bytes()).hexdigest(),
            'scope':'Actual Redis pending reclaim and PG stale lease/version fencing in isolated stream and restored DB. Clock expiry injected; no live worker or business queue stopped.'}
        (ROOT/'datasets/m6_acceptance/queue_replay_recovery.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps(result))
