"""L1 tests on isolated real services; excluded from default offline unittest run."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
for folder in ("agent", "data-persistence", "data-pipeline", "toolset"):
    sys.path.insert(0, str(ROOT / folder))


@unittest.skipUnless(os.getenv("M0_REAL_SERVICES") == "1", "isolated M0 services not selected")
class RealServiceBaseline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from agent.platform_bootstrap import apply_platform_schema
        cls.dsn = os.environ["TEST_POSTGRES_DSN"]
        # Prevent accidental invocation against a normal business database.
        with psycopg.connect(cls.dsn) as conn:
            if conn.execute("select current_database()").fetchone()[0] != "m0_acceptance":
                raise RuntimeError("requires disposable m0_acceptance database")
        apply_platform_schema(cls.dsn)

    def test_sql_inventory_matches_real_tables(self):
        import psycopg
        inventory = json.loads((ROOT / "evals/upgrade/source_inventory.json").read_text(encoding="utf-8"))
        with psycopg.connect(self.dsn) as conn:
            actual = {r[0] for r in conn.execute("select tablename from pg_tables where schemaname='public'")}
            self.assertTrue({t["name"] for t in inventory["tables"]} <= actual)
            columns = {r[0] for r in conn.execute("select column_name from information_schema.columns where table_name='document_versions'")}
            self.assertTrue({"tenant_id", "doc_id", "version", "content_hash", "object_key"} <= columns)

    def test_upload_object_sql_outbox_and_current_acl(self):
        import psycopg
        from storage.object_store import MinioObjectStore
        from agent.service.document_lifecycle import DocumentLifecycleService
        from agent.authz.postgres_store import PostgresPermissionStore

        # A bounded readiness wait for this disposable Minio, never a fallback.
        objects = None
        for attempt in range(20):
            try:
                objects = MinioObjectStore(os.environ["M0_OBJECT_ENDPOINT"], os.getenv("M0_OBJECT_ACCESS_KEY", "m0_test_user"), os.getenv("M0_OBJECT_SECRET_KEY", "m0_synthetic_only"), "m0-acceptance")
                break
            except Exception:
                if attempt == 19:
                    raise
                time.sleep(.2)
        service = DocumentLifecycleService(self.dsn, objects)
        tenant = "m0-" + uuid4().hex
        identity = "alice"
        content = (ROOT / "evals/upgrade/fixtures/multimodal/native.pdf").read_bytes()
        key = "m0-" + uuid4().hex
        registered = service.register_upload(content, "same-name.pdf", tenant_id=tenant,
                    user_id=identity, visibility="users", subject_ids=[identity], idempotency_key=key)
        try:
            repeated = service.register_upload(content, "same-name.pdf", tenant_id=tenant,
                    user_id=identity, visibility="users", subject_ids=[identity], idempotency_key=key)
            self.assertEqual(registered.job_id, repeated.job_id)
            self.assertEqual(objects.get_bytes(registered.object_key), content)
            acl = PostgresPermissionStore(self.dsn)
            self.assertTrue(acl.can_access_document(identity, tenant, registered.doc_id))
            self.assertFalse(acl.can_access_document("bob", tenant, registered.doc_id))
            self.assertFalse(acl.can_access_document(identity, "m0-other-tenant", registered.doc_id))
            with psycopg.connect(self.dsn) as conn:
                row = conn.execute("select content_hash from document_versions where tenant_id=%s and doc_id=%s", (tenant, registered.doc_id)).fetchone()
                self.assertEqual(row[0], hashlib.sha256(content).hexdigest())
                self.assertEqual(conn.execute("select count(*) from platform_outbox where job_id=%s", (registered.job_id,)).fetchone()[0], 1)
            deletion_job = service.mark_deleted(tenant, registered.doc_id, identity)
            self.assertTrue(deletion_job)
            self.assertIsNone(service.get_document(tenant, registered.doc_id))
            self.assertFalse(acl.can_access_document(identity, tenant, registered.doc_id))
        finally:
            objects.delete(registered.object_key)
            with psycopg.connect(self.dsn) as conn:
                conn.execute("delete from platform_jobs where tenant_id=%s", (tenant,))
                conn.execute("delete from deletion_tombstones where tenant_id=%s", (tenant,))
                conn.execute("delete from documents where tenant_id=%s", (tenant,))

    def test_real_redis_delivery_ack_and_metrics(self):
        from agent.jobs.queue import RedisJobQueue

        async def scenario():
            stream = "m0:platform:" + uuid4().hex
            queue = RedisJobQueue(os.environ["TEST_REDIS_URL"], stream=stream, group="m0-workers")
            try:
                await queue.ensure_group()
                await queue.enqueue("job-synthetic", outbox_id=1)
                entries = await queue.read("m0-worker", block_ms=100)
                message_id, fields = entries[0][1][0]
                self.assertEqual(fields["job_id"], "job-synthetic")
                await queue.ack(message_id)
                metrics = await queue.runtime_metrics()
                self.assertEqual(metrics["stream_length"], 0)
                self.assertEqual(metrics["counters"]["acknowledged"], 1)
            finally:
                await queue.redis.delete(stream, stream + ":metrics")
                await queue.redis.aclose()
        asyncio.run(scenario())

    def test_multimodal_fixture_labels(self):
        import fitz
        folder = ROOT / "evals/upgrade/fixtures/multimodal"
        with fitz.open(folder / "native.pdf") as doc:
            self.assertEqual(len(doc), 2)
            self.assertIn("1,234", doc[0].get_text())
        with fitz.open(folder / "scan.pdf") as doc:
            self.assertEqual(len(doc), 2)
            self.assertTrue(all(not p.get_text().strip() for p in doc))
        with fitz.open(folder / "rotated.pdf") as doc:
            self.assertEqual(doc[0].rotation, 90)
        with fitz.open(folder / "encrypted.pdf") as doc:
            self.assertTrue(doc.needs_pass)
            self.assertTrue(doc.authenticate("synthetic-test-only"))
        with self.assertRaises(Exception):
            fitz.open(folder / "corrupt.pdf")


if __name__ == "__main__":
    unittest.main()
