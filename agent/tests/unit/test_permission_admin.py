from pathlib import Path

from agent.authz.store import PermissionStore


def test_acl_visibility_for_user_and_department(tmp_path: Path):
    store = PermissionStore(str(tmp_path / "authz.sqlite3"))
    store.upsert_user("u1", "User", "d1")
    store.upsert_user("u2", "Other", "d2")
    store.set_document_acl("doc-user", "t1", "User doc", "users", ["u1"])
    store.set_document_acl("doc-dept", "t1", "Dept doc", "departments", ["d2"])
    store.set_document_acl("doc-all", "t1", "All doc", "all")
    assert store.allowed_doc_ids("u1", "t1") == {"doc-user", "doc-all"}
    assert store.allowed_doc_ids("u2", "t1") == {"doc-dept", "doc-all"}


def test_permission_lookup_fails_closed(monkeypatch, tmp_path: Path):
    store = PermissionStore(str(tmp_path / "authz.sqlite3"))
    monkeypatch.setattr(store, "allowed_doc_ids", lambda *_: (_ for _ in ()).throw(RuntimeError("db unavailable")))
    assert store.allowed_doc_ids_fail_closed("u1", "t1") == set()
