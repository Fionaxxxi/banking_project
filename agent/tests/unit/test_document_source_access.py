from pathlib import Path

import pytest
from fastapi import HTTPException

from agent.api.document_routes import _resolve_source_path, view_document_source
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.authz.store import permission_store


def test_resolve_uploaded_source_stays_under_data_root(tmp_path, monkeypatch):
    from storage import document_store

    documents_dir = tmp_path / "documents"
    source = tmp_path / "raws" / "uploads" / "doc-1" / "report.pdf"
    documents_dir.mkdir()
    source.parent.mkdir(parents=True)
    source.write_bytes(b"%PDF-test")
    monkeypatch.setattr(document_store, "DOCS_DIR", str(documents_dir))

    resolved = _resolve_source_path(
        "doc-1", {"metadata": {"filename": "../../report.pdf"}}
    )

    assert resolved == source.resolve()


def test_source_endpoint_denies_document_outside_acl(monkeypatch):
    monkeypatch.setattr(
        permission_store, "can_access_document", lambda *args, **kwargs: False
    )
    token = current_access_context.set(
        AccessContext(user_id="user-1", tenant_id="tenant-1")
    )
    try:
        with pytest.raises(HTTPException) as exc:
            view_document_source("denied")
        assert exc.value.status_code == 404
    finally:
        current_access_context.reset(token)
