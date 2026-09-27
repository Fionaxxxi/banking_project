import os
from uuid import uuid4

import pytest

pytestmark=pytest.mark.skipif(not os.getenv("TEST_POSTGRES_DSN"),reason="TEST_POSTGRES_DSN not configured")


def test_platform_job_idempotency_outbox_and_optimistic_progress():
    from agent.jobs.models import JobCreate
    from agent.jobs.store import PostgresJobStore,JobVersionConflict
    from agent.platform_bootstrap import apply_platform_schema
    dsn=os.environ["TEST_POSTGRES_DSN"];apply_platform_schema(dsn);store=PostgresJobStore(dsn);key=f"test-{uuid4().hex}"
    request=JobCreate(tenant_id="test",job_type="contract",idempotency_key=key,payload={"x":1})
    first,created=store.create(request);second,created_again=store.create(request)
    assert created and not created_again and first.id==second.id
    claimed=store.claim_outbox("test-dispatcher",research_id=None) if False else store.claim_outbox("test-dispatcher")
    assert first.id in {row["job_id"] for row in claimed}
    running=store.start(first.id,"worker-1");assert running is not None
    updated=store.update_progress(first.id,50,{"stage":"half"},expected_version=running.version);assert updated.progress==50
    with pytest.raises(JobVersionConflict):store.update_progress(first.id,60,{},expected_version=running.version)
    store.finish(first.id,{"ok":True});assert store.get(first.id).status.value=="succeeded"
