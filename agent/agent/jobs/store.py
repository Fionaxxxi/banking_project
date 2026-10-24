from __future__ import annotations

import json
import base64
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from agent.database import pooled_connection

from .models import JobCreate, JobRecord, JobStatus


class JobVersionConflict(RuntimeError):
    pass


class PostgresJobStore:
    """PostgreSQL is the source of truth; Redis only distributes job IDs."""

    def __init__(self, dsn: str):
        if not dsn:
            raise ValueError("DATABASE_URL is required")
        self.dsn = dsn

    def _connect(self):
        return pooled_connection(self.dsn)

    @staticmethod
    def _record(row: dict) -> JobRecord:
        data = dict(row)
        for key in ("created_at", "updated_at"):
            if data.get(key):
                data[key] = data[key].isoformat()
        return JobRecord.model_validate(data)

    def create(self, request: JobCreate) -> tuple[JobRecord, bool]:
        job_id = f"job-{uuid4().hex}"
        payload = json.dumps(request.payload, ensure_ascii=False)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """INSERT INTO platform_jobs
                   (id,tenant_id,job_type,resource_id,priority,payload,max_attempts,
                    idempotency_key,trace_id)
                   VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s)
                   ON CONFLICT(tenant_id,job_type,idempotency_key) DO NOTHING
                   RETURNING *""",
                (job_id, request.tenant_id, request.job_type, request.resource_id,
                 request.priority, payload, request.max_attempts,
                 request.idempotency_key, request.trace_id),
            )
            row = cur.fetchone()
            created = row is not None
            if row is None:
                cur.execute(
                    "SELECT * FROM platform_jobs WHERE tenant_id=%s AND job_type=%s AND idempotency_key=%s",
                    (request.tenant_id, request.job_type, request.idempotency_key),
                )
                row = cur.fetchone()
            if created:
                cur.execute(
                    "INSERT INTO platform_outbox(job_id,tenant_id,priority,payload) VALUES(%s,%s,%s,%s::jsonb)",
                    (job_id, request.tenant_id, request.priority, json.dumps({"job_id": job_id})),
                )
                cur.execute(
                    "INSERT INTO platform_job_events(job_id,event_type,payload) VALUES(%s,'queued','{}'::jsonb)",
                    (job_id,),
                )
        return self._record(row), created

    def get(self, job_id: str, tenant_id: str | None = None) -> JobRecord | None:
        sql = "SELECT * FROM platform_jobs WHERE id=%s"
        args: tuple = (job_id,)
        if tenant_id is not None:
            sql += " AND tenant_id=%s"
            args += (tenant_id,)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(sql, args)
            row = cur.fetchone()
        return self._record(row) if row else None

    @staticmethod
    def _decode_cursor(cursor: str | None) -> tuple[str, str] | None:
        if not cursor:
            return None
        try:
            created_at, job_id = base64.urlsafe_b64decode(cursor.encode() + b"=" * (-len(cursor) % 4)).decode().split("|", 1)
            return created_at, job_id
        except Exception as exc:
            raise ValueError("invalid cursor") from exc

    @staticmethod
    def _encode_cursor(created_at, job_id: str) -> str:
        return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{job_id}".encode()).decode().rstrip("=")

    def list_for_tenant(self, tenant_id: str, *, limit: int = 20, cursor: str | None = None, status: str | None = None) -> dict:
        position = self._decode_cursor(cursor)
        clauses = ["tenant_id=%s"]
        args: list = [tenant_id]
        if status:
            clauses.append("status=%s")
            args.append(status)
        if position:
            clauses.append("(created_at,id)<(%s::timestamptz,%s)")
            args.extend(position)
        args.append(limit + 1)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT * FROM platform_jobs WHERE {' AND '.join(clauses)} ORDER BY created_at DESC,id DESC LIMIT %s",
                args,
            )
            rows = list(cur.fetchall())
        has_more = len(rows) > limit
        rows = rows[:limit]
        next_cursor = self._encode_cursor(rows[-1]["created_at"], rows[-1]["id"]) if has_more and rows else None
        return {"items": [self._record(row) for row in rows], "next_cursor": next_cursor, "has_more": has_more}

    def runtime_metrics(self, tenant_id: str | None = None) -> dict:
        where = "WHERE tenant_id=%s" if tenant_id else ""
        args = (tenant_id,) if tenant_id else ()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(f"SELECT status,count(*) AS count FROM platform_jobs {where} GROUP BY status", args)
            by_status = {row["status"]: row["count"] for row in cur.fetchall()}
            cur.execute(f"SELECT job_type,count(*) AS count FROM platform_jobs {where} GROUP BY job_type", args)
            by_type = {row["job_type"]: row["count"] for row in cur.fetchall()}
            outbox_where = "WHERE published_at IS NULL" + (" AND tenant_id=%s" if tenant_id else "")
            cur.execute(f"SELECT count(*) AS count,COALESCE(EXTRACT(EPOCH FROM NOW()-MIN(created_at)),0) AS oldest_seconds FROM platform_outbox {outbox_where}", args)
            outbox = cur.fetchone()
            cur.execute(f"SELECT COALESCE(EXTRACT(EPOCH FROM NOW()-MIN(created_at)),0) AS seconds FROM platform_jobs {where + (' AND ' if where else 'WHERE ')} status='queued'", args)
            oldest = cur.fetchone()
        return {
            "backend": "postgresql",
            "jobs_by_status": by_status,
            "jobs_by_type": by_type,
            "pending_outbox": int(outbox["count"]),
            "oldest_outbox_seconds": float(outbox["oldest_seconds"]),
            "oldest_queued_seconds": float(oldest["seconds"]),
            "failed_jobs": int(by_status.get("failed", 0)),
        }

    def request_cancel(self, job_id: str, tenant_id: str) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """UPDATE platform_jobs SET cancel_requested=TRUE,updated_at=NOW(),version=version+1
                   WHERE id=%s AND tenant_id=%s AND status IN ('queued','running','paused')""",
                (job_id, tenant_id),
            )
            return cur.rowcount == 1

    def start(self, job_id: str, worker_id: str) -> JobRecord | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """UPDATE platform_jobs SET status='running',worker_id=%s,attempt=attempt+1,
                   started_at=COALESCE(started_at,NOW()),updated_at=NOW(),version=version+1
                   WHERE id=%s AND (status='queued' OR (status='running' AND updated_at<NOW()-INTERVAL '5 minutes')) AND cancel_requested=FALSE
                   RETURNING *""",
                (worker_id, job_id),
            )
            row = cur.fetchone()
            if row:
                cur.execute("INSERT INTO platform_job_events(job_id,event_type,payload) VALUES(%s,'started',%s::jsonb)", (job_id, json.dumps({"worker_id": worker_id})))
        return self._record(row) if row else None

    def update_progress(self, job_id: str, progress: int, checkpoint: dict, *, expected_version: int) -> JobRecord:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """UPDATE platform_jobs SET progress=%s,checkpoint=%s::jsonb,updated_at=NOW(),version=version+1
                   WHERE id=%s AND version=%s AND status='running' RETURNING *""",
                (max(0, min(100, progress)), json.dumps(checkpoint, ensure_ascii=False), job_id, expected_version),
            )
            row = cur.fetchone()
        if not row:
            raise JobVersionConflict(job_id)
        return self._record(row)

    def renew_lease(self, job_id: str, worker_id: str, expected_version: int) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE platform_jobs SET updated_at=NOW() WHERE id=%s AND worker_id=%s AND version=%s AND status='running' AND NOT cancel_requested",(job_id,worker_id,expected_version))
            return cur.rowcount==1

    def recover_stale_jobs(self) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT * FROM platform_jobs WHERE status IN ('queued','running') AND (cancel_requested OR (status='running' AND updated_at<NOW()-INTERVAL '5 minutes')) ORDER BY updated_at LIMIT 100 FOR UPDATE SKIP LOCKED")
            for row in cur.fetchall():
                status='cancelled' if row['cancel_requested'] else 'queued' if row['attempt']<row['max_attempts'] else 'failed'
                cur.execute("UPDATE platform_jobs SET status=%s,worker_id=NULL,version=version+1,updated_at=NOW(),completed_at=CASE WHEN %s='queued' THEN NULL ELSE NOW() END WHERE id=%s",(status,status,row['id']))
                if status=='queued':cur.execute('INSERT INTO platform_outbox(job_id,tenant_id,priority,payload) VALUES(%s,%s,%s,%s::jsonb)',(row['id'],row['tenant_id'],row['priority'],json.dumps({'job_id':row['id']})))
                if status in {'failed','cancelled'} and row['job_type']=='knowledge_ingestion':
                    cur.execute("UPDATE knowledge_versions SET status=%s WHERE job_id=%s AND status NOT IN('active','deleted','stale')",(status,row['id']))

    def finish(self, job_id: str, result: dict, *, expected_version: int | None = None, worker_id: str | None = None) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """UPDATE platform_jobs SET status='succeeded',progress=100,result=%s::jsonb,
                   completed_at=NOW(),updated_at=NOW(),version=version+1 WHERE id=%s
                   AND status='running' AND cancel_requested=FALSE
                   AND (%s::integer IS NULL OR version=%s) AND (%s::text IS NULL OR worker_id=%s)""",
                (json.dumps(result, ensure_ascii=False), job_id, expected_version, expected_version, worker_id, worker_id),
            )
            if cur.rowcount != 1:
                raise JobVersionConflict(job_id)
            cur.execute("INSERT INTO platform_job_events(job_id,event_type,payload) VALUES(%s,'succeeded',%s::jsonb)", (job_id, json.dumps(result, ensure_ascii=False)))

    def fail(self, job_id: str, category: str, message: str, *, retry: bool, expected_version: int | None = None, worker_id: str | None = None) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT * FROM platform_jobs WHERE id=%s FOR UPDATE", (job_id,))
            row = cur.fetchone()
            if not row:
                return
            if row['status'] != 'running' or row['cancel_requested'] or (expected_version is not None and row['version'] != expected_version) or (worker_id is not None and row['worker_id'] != worker_id):
                raise JobVersionConflict(job_id)
            should_retry = retry and row["attempt"] < row["max_attempts"]
            status = "queued" if should_retry else "failed"
            cur.execute(
                """UPDATE platform_jobs SET status=%s,error_category=%s,error_message=%s,
                   worker_id=NULL,updated_at=NOW(),completed_at=CASE WHEN %s='failed' THEN NOW() ELSE NULL END,
                   version=version+1 WHERE id=%s""",
                (status, category, message[:2000], status, job_id),
            )
            cur.execute("INSERT INTO platform_job_events(job_id,event_type,payload) VALUES(%s,%s,%s::jsonb)", (job_id, status, json.dumps({"category": category, "message": message[:500]})))
            if should_retry:
                cur.execute("INSERT INTO platform_outbox(job_id,tenant_id,priority,payload) VALUES(%s,%s,%s,%s::jsonb)", (job_id, row["tenant_id"], row["priority"], json.dumps({"job_id": job_id})))

    def claim_outbox(self, dispatcher_id: str, limit: int = 100, lease_seconds: int = 60, max_per_tenant: int = 5) -> list[dict]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """WITH available AS (
                     SELECT *,row_number() OVER(PARTITION BY tenant_id ORDER BY priority DESC,id) tenant_rank
                     FROM platform_outbox WHERE published_at IS NULL
                       AND (claimed_at IS NULL OR claimed_at < NOW()-(%s * INTERVAL '1 second'))
                   ), candidates AS (
                     SELECT id FROM available WHERE tenant_rank<=%s ORDER BY priority DESC,id LIMIT %s FOR UPDATE SKIP LOCKED
                   )
                   UPDATE platform_outbox o SET claimed_by=%s,claimed_at=NOW(),attempts=o.attempts+1
                   FROM candidates c WHERE o.id=c.id RETURNING o.*""",
                (lease_seconds, max_per_tenant, limit, dispatcher_id),
            )
            return list(cur.fetchall())

    def mark_published(self, outbox_id: int) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE platform_outbox SET published_at=NOW() WHERE id=%s AND published_at IS NULL", (outbox_id,))

    def release_outbox(self, outbox_id: int) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE platform_outbox SET claimed_by=NULL,claimed_at=NULL WHERE id=%s AND published_at IS NULL", (outbox_id,))
