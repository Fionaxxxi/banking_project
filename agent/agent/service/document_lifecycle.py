from __future__ import annotations

import hashlib
import json
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from agent.jobs.models import JobCreate
from agent.jobs.store import PostgresJobStore


@dataclass
class RegisteredUpload:
    doc_id: str
    version: int
    job_id: str
    status: str
    object_key: str


class DocumentLifecycleService:
    def __init__(self, dsn: str, object_store, job_store: PostgresJobStore | None = None):
        self.dsn = dsn
        self.objects = object_store
        self.jobs = job_store or PostgresJobStore(dsn)

    def register_upload(self, content: bytes, filename: str, *, tenant_id: str, user_id: str,
                        visibility: str, subject_ids: list[str], idempotency_key: str,
                        trace_id: str = "") -> RegisteredUpload:
        safe_name = Path(filename).name or "document"
        digest = hashlib.sha256(content).hexdigest()
        mime_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn, conn.cursor() as cur:
            cur.execute("""SELECT id,status,payload FROM platform_jobs
                WHERE tenant_id=%s AND job_type='document_ingestion' AND idempotency_key=%s""",
                (tenant_id, idempotency_key))
            existing = cur.fetchone()
        if existing:
            payload = existing["payload"]
            return RegisteredUpload(payload["doc_id"], int(payload["version"]), existing["id"], existing["status"], payload["object_key"])
        doc_id = f"upload-{uuid4().hex}"
        version = 1
        job_id = f"job-{uuid4().hex}"
        object_key = f"tenants/{tenant_id}/documents/{doc_id}/v{version}/source/{safe_name}"
        self.objects.put_bytes(object_key, content, mime_type)
        try:
            with psycopg.connect(self.dsn, row_factory=dict_row) as conn, conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO documents(tenant_id,doc_id,title,source_type,source_url,
                       owner_user_id,status) VALUES(%s,%s,%s,'upload',%s,%s,'uploaded')""",
                    (tenant_id, doc_id, Path(safe_name).stem, f"upload://{tenant_id}/{doc_id}/{safe_name}", user_id),
                )
                cur.execute(
                    """INSERT INTO document_versions(tenant_id,doc_id,version,status,content_hash,
                       filename,mime_type,size_bytes,object_key,created_by)
                       VALUES(%s,%s,%s,'uploaded',%s,%s,%s,%s,%s,%s)""",
                    (tenant_id, doc_id, version, digest, safe_name, mime_type, len(content), object_key, user_id),
                )
                acl = [("all", "*")] if visibility == "all" else [
                    ("user" if visibility == "users" else "department", value) for value in subject_ids
                ]
                cur.executemany(
                    "INSERT INTO document_acl(tenant_id,doc_id,subject_type,subject_id) VALUES(%s,%s,%s,%s)",
                    [(tenant_id, doc_id, kind, subject) for kind, subject in acl],
                )
                payload = {"doc_id": doc_id, "version": version, "object_key": object_key,
                           "filename": safe_name, "tenant_id": tenant_id, "user_id": user_id}
                cur.execute("""INSERT INTO platform_jobs(id,tenant_id,job_type,resource_id,priority,payload,
                    max_attempts,idempotency_key,trace_id) VALUES(%s,%s,'document_ingestion',%s,5,%s::jsonb,3,%s,%s)""",
                    (job_id, tenant_id, doc_id, json.dumps(payload, ensure_ascii=False), idempotency_key, trace_id))
                cur.execute("INSERT INTO platform_outbox(job_id,tenant_id,priority,payload) VALUES(%s,%s,5,%s::jsonb)",
                    (job_id, tenant_id, json.dumps({"job_id": job_id})))
                cur.execute("INSERT INTO platform_job_events(job_id,event_type,payload) VALUES(%s,'queued','{}'::jsonb)", (job_id,))
        except Exception:
            self.objects.delete(object_key)
            raise
        return RegisteredUpload(doc_id, version, job_id, "queued", object_key)

    def get_document(self, tenant_id: str, doc_id: str) -> dict | None:
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT d.*,v.filename,v.mime_type,v.size_bytes,v.object_key,v.chunk_count,
                   v.block_count,v.error_code,v.error_message
                   FROM documents d LEFT JOIN document_versions v
                     ON v.tenant_id=d.tenant_id AND v.doc_id=d.doc_id AND v.version=d.active_version
                   WHERE d.tenant_id=%s AND d.doc_id=%s AND d.deleted_at IS NULL""",
                (tenant_id, doc_id),
            )
            row = cur.fetchone()
        return dict(row) if row else None

    def mark_deleted(self, tenant_id: str, doc_id: str, actor_user_id: str) -> str:
        idempotency_key = f"delete:{doc_id}"
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("UPDATE documents SET status='deleting',deleted_at=NOW(),updated_at=NOW() WHERE tenant_id=%s AND doc_id=%s AND deleted_at IS NULL", (tenant_id, doc_id))
            if cur.rowcount != 1:
                raise KeyError(doc_id)
            cur.execute("""INSERT INTO deletion_tombstones(tenant_id,resource_type,resource_id,reason)
                VALUES(%s,'document',%s,%s) ON CONFLICT(tenant_id,resource_type,resource_id) DO NOTHING""",
                (tenant_id, doc_id, f"deleted by {actor_user_id}"))
        job, _ = self.jobs.create(JobCreate(tenant_id=tenant_id, job_type="document_deletion",
            resource_id=doc_id, idempotency_key=idempotency_key, payload={"doc_id": doc_id, "tenant_id": tenant_id}))
        return job.id
