from agent.api import document_routes
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.authz.store import PermissionStore


def _document(doc_id: str, *, uploaded_by: str = "", source_type: str = "local") -> dict:
    metadata = {"source_type": source_type, "filename": f"{doc_id}.pdf"}
    if uploaded_by:
        metadata["uploaded_by"] = uploaded_by
    return {
        "doc_id": doc_id,
        "title": doc_id,
        "content": f"content for {doc_id}",
        "source_url": f"{source_type}://t1/{doc_id}",
        "metadata": metadata,
        "chunks": [{"chunk_id": f"{doc_id}-1"}],
        "content_blocks": [{"block_type": "paragraph", "text": doc_id}],
    }


def _store(tmp_path) -> PermissionStore:
    store = PermissionStore(str(tmp_path / "authz.sqlite3"))
    store.upsert_department("risk", "Risk")
    store.upsert_department("finance", "Finance")
    store.upsert_user("u1", "User One", "risk", tenant_id="t1")
    store.upsert_user("u2", "User Two", "finance", tenant_id="t1")
    store.upsert_user("admin", "Administrator", tenant_id="t1")
    store.set_document_acl("doc-all", "t1", "All", "all")
    store.set_document_acl("doc-user", "t1", "User", "users", ["u1"])
    store.set_document_acl("doc-dept", "t1", "Department", "departments", ["risk"])
    store.set_document_acl("doc-denied", "t1", "Denied", "users", ["u2"])
    store.set_document_acl("doc-other-tenant", "t2", "Other tenant", "all")
    return store


def test_user_lists_only_acl_documents_and_marks_own_upload(tmp_path, monkeypatch):
    store = _store(tmp_path)
    documents = {
        "doc-all": _document("doc-all"),
        "doc-user": _document("doc-user", uploaded_by="u1", source_type="upload"),
        "doc-dept": _document("doc-dept"),
        "doc-denied": _document("doc-denied", uploaded_by="u2", source_type="upload"),
    }
    monkeypatch.setattr(document_routes, "permission_store", store)
    monkeypatch.setattr("storage.document_store.load_document", lambda doc_id: documents.get(doc_id))
    monkeypatch.setattr(document_routes, "_resolve_source_path", lambda *_args: None)
    token = current_access_context.set(AccessContext(user_id="u1", tenant_id="t1", roles={"analyst"}))
    try:
        result = document_routes.list_knowledge_documents(
            page=1, page_size=20, q="", source_type="all", ownership="all"
        )
    finally:
        current_access_context.reset(token)

    assert {item["doc_id"] for item in result["items"]} == {"doc-all", "doc-user", "doc-dept"}
    own = next(item for item in result["items"] if item["doc_id"] == "doc-user")
    assert own["is_own_upload"] is True
    assert own["access_reason"] == "own_upload"
    assert all(item["acl_entries"] == [] for item in result["items"])


def test_admin_lists_all_tenant_documents_and_acl_entries(tmp_path, monkeypatch):
    store = _store(tmp_path)
    documents = {doc_id: _document(doc_id) for doc_id in ("doc-all", "doc-user", "doc-dept", "doc-denied")}
    monkeypatch.setattr(document_routes, "permission_store", store)
    monkeypatch.setattr("storage.document_store.load_document", lambda doc_id: documents.get(doc_id))
    monkeypatch.setattr(document_routes, "_resolve_source_path", lambda *_args: None)
    token = current_access_context.set(AccessContext(user_id="admin", tenant_id="t1", roles={"admin"}, permissions={"*"}))
    try:
        result = document_routes.list_knowledge_documents(
            page=1, page_size=20, q="", source_type="all", ownership="all"
        )
    finally:
        current_access_context.reset(token)

    assert result["is_admin"] is True
    assert {item["doc_id"] for item in result["items"]} == {"doc-all", "doc-user", "doc-dept", "doc-denied"}
    assert all(item["acl_entries"] for item in result["items"])


def test_document_detail_remains_fail_closed(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(document_routes, "permission_store", store)
    monkeypatch.setattr("storage.document_store.load_document", lambda doc_id: _document(doc_id))
    token = current_access_context.set(AccessContext(user_id="u1", tenant_id="t1", roles={"analyst"}))
    try:
        allowed = document_routes.view_document("doc-user")
        try:
            document_routes.view_document("doc-denied")
            denied = False
        except Exception as exc:
            denied = getattr(exc, "status_code", None) == 404
    finally:
        current_access_context.reset(token)

    assert allowed["content"] == "content for doc-user"
    assert denied is True
