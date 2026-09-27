from pathlib import Path

import pytest

from agent.jobs.models import JobCreate, JobRecord, JobStatus
from storage.object_store import FileObjectStore


def test_file_object_store_rejects_escape_and_round_trips(tmp_path):
    store=FileObjectStore(tmp_path/"objects")
    assert store.put_bytes("tenant/doc/source.pdf",b"pdf","application/pdf")=="tenant/doc/source.pdf"
    assert store.get_bytes("tenant/doc/source.pdf")==b"pdf"
    with pytest.raises(ValueError):store.put_bytes("../outside",b"bad")
    store.delete("tenant/doc/source.pdf")
    assert not (tmp_path/"objects"/"tenant"/"doc"/"source.pdf").exists()


def test_platform_job_contract_has_tenant_idempotency_and_checkpoint():
    request=JobCreate(tenant_id="t1",job_type="document_ingestion",resource_id="d1",idempotency_key="upload-1")
    record=JobRecord(id="j1",tenant_id=request.tenant_id,job_type=request.job_type,resource_id=request.resource_id,
        status=JobStatus.QUEUED,idempotency_key=request.idempotency_key,checkpoint={"stage":"uploaded"})
    assert record.status is JobStatus.QUEUED
    assert record.checkpoint["stage"]=="uploaded"
