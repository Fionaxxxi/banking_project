from __future__ import annotations

import asyncio
import os
import socket
from contextlib import suppress

import psycopg
from psycopg.rows import dict_row

from agent.jobs.queue import RedisJobQueue
from agent.jobs.store import PostgresJobStore, JobVersionConflict
from agent.logger.logger import get_logger
from agent.trace.trace_id import TraceContext

logger = get_logger(__name__)


def _run_document_ingestion(job, database_url: str) -> dict:
    from agent.service.document_ingestion import process_registered_document
    from storage.object_store import get_object_store

    payload = job.payload
    content = get_object_store().get_bytes(payload["object_key"])
    return process_registered_document(
        doc_id=payload["doc_id"], version=int(payload["version"]), content=content,
        filename=payload["filename"], tenant_id=job.tenant_id,
        user_id=payload.get("user_id", ""), database_url=database_url,
    )


def _run_document_deletion(job, database_url: str) -> dict:
    from storage.document_store import delete_document
    from storage.object_store import get_object_store
    from storage.milvus_store import MilvusStore
    from retrieval.bm25_index import BM25Index

    doc_id = job.resource_id
    with psycopg.connect(database_url, row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute("SELECT object_key FROM document_versions WHERE tenant_id=%s AND doc_id=%s", (job.tenant_id, doc_id))
        keys = [row["object_key"] for row in cur.fetchall()]
    objects = get_object_store()
    for key in keys:
        objects.delete(key)
    MilvusStore(host=os.getenv("MILVUS_HOST", "localhost"), port=os.getenv("MILVUS_PORT", "19530")).delete_by_doc_ids([doc_id])
    delete_document(doc_id)
    bm25=BM25Index();bm25.build_from_documents();bm25.save(BM25Index.default_index_path())
    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM document_acl WHERE tenant_id=%s AND doc_id=%s", (job.tenant_id, doc_id))
        cur.execute("UPDATE documents SET status='deleted',updated_at=NOW() WHERE tenant_id=%s AND doc_id=%s", (job.tenant_id, doc_id))
        cur.execute("UPDATE deletion_tombstones SET status='completed',completed_at=NOW() WHERE tenant_id=%s AND resource_type='document' AND resource_id=%s", (job.tenant_id, doc_id))
    return {"doc_id": doc_id, "deleted": True, "objects_deleted": len(keys)}


HANDLERS = {"document_ingestion": _run_document_ingestion, "document_deletion": _run_document_deletion}
from agent.knowledge.jobs import ingest as _knowledge_ingest, delete as _knowledge_delete
HANDLERS.update(knowledge_ingestion=_knowledge_ingest,knowledge_deletion=_knowledge_delete)
from agent.knowledge.vision_service import run as _vision_analysis
HANDLERS['vision_analysis']=_vision_analysis
from agent.knowledge.wiki_service import run as _wiki_build
HANDLERS['knowledge_wiki_build']=_wiki_build


async def renew_job_lease(store,queue,job,worker_id):
    while True:
        await asyncio.sleep(10)
        if not await asyncio.to_thread(store.renew_lease,job.id,worker_id,job.version):return
        await queue.heartbeat(worker_id)


async def run() -> None:
    database_url = os.environ["DATABASE_URL"]
    from agent.platform_bootstrap import apply_platform_schema
    await asyncio.to_thread(apply_platform_schema, database_url)
    store = PostgresJobStore(database_url)
    queue = RedisJobQueue(os.environ["REDIS_URL"])
    worker_id = os.getenv("PLATFORM_WORKER_ID", socket.gethostname())
    while True:
        await queue.heartbeat(worker_id)
        messages = await queue.read(worker_id)
        if not messages:
            continue
        for _stream, entries in messages:
            for message_id, fields in entries:
                job_id = fields.get("job_id", "")
                job = await asyncio.to_thread(store.start, job_id, worker_id)
                if not job:
                    await queue.ack(message_id)
                    continue
                if job.cancel_requested:
                    await queue.ack(message_id)
                    continue
                handler = HANDLERS.get(job.job_type)
                if not handler:
                    await asyncio.to_thread(store.fail, job.id, "application", f"unknown job type: {job.job_type}", retry=False, expected_version=job.version, worker_id=worker_id)
                    await queue.ack(message_id)
                    continue
                renewal=asyncio.create_task(renew_job_lease(store,queue,job,worker_id))
                try:
                    with TraceContext(job.trace_id or job.id):
                        result = await asyncio.to_thread(handler, job, database_url)
                        await asyncio.to_thread(store.finish, job.id, result, expected_version=job.version, worker_id=worker_id)
                except JobVersionConflict:
                    logger.info("platform job lease no longer current job_id=%s", job.id)
                except Exception as exc:
                    logger.exception("platform job failed job_id=%s type=%s", job.id, job.job_type)
                    try:
                        await asyncio.to_thread(store.fail, job.id, "application", str(exc), retry=True, expected_version=job.version, worker_id=worker_id)
                    except JobVersionConflict:
                        logger.info("platform job failure ignored after lease changed job_id=%s", job.id)
                finally:
                    renewal.cancel()
                    with suppress(asyncio.CancelledError):await renewal
                    await queue.ack(message_id)


if __name__ == "__main__":
    asyncio.run(run())
