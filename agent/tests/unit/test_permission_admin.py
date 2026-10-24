from pathlib import Path

from agent.authz.store import PermissionStore


def test_acl_visibility_for_user_and_department(tmp_path: Path):
    store = PermissionStore(str(tmp_path / "authz.sqlite3"))
    store.upsert_user("u1", "User", "d1", tenant_id="t1")
    store.upsert_user("u2", "Other", "d2", tenant_id="t1")
    store.set_document_acl("doc-user", "t1", "User doc", "users", ["u1"])
    store.set_document_acl("doc-dept", "t1", "Dept doc", "departments", ["d2"])
    store.set_document_acl("doc-all", "t1", "All doc", "all")
    assert store.allowed_doc_ids("u1", "t1") == {"doc-user", "doc-all"}
    assert store.allowed_doc_ids("u2", "t1") == {"doc-dept", "doc-all"}


def test_permission_lookup_fails_closed(monkeypatch, tmp_path: Path):
    store = PermissionStore(str(tmp_path / "authz.sqlite3"))
    monkeypatch.setattr(store, "allowed_doc_ids", lambda *_: (_ for _ in ()).throw(RuntimeError("db unavailable")))
    assert store.allowed_doc_ids_fail_closed("u1", "t1") == set()


def test_additive_grant_and_exact_revoke_preserve_existing_acl(tmp_path: Path):
    store = PermissionStore(str(tmp_path / "authz.sqlite3"))
    store.upsert_user("eval", "Evaluator", tenant_id="t1")
    store.set_document_acl("doc-1", "t1", "Existing", "departments", ["risk"])

    created = store.grant_document_access("doc-1", "t1", "Ignored", "user", "eval")

    assert created == {"document_created": False, "acl_created": True}
    assert store.allowed_doc_ids("eval", "t1") == {"doc-1"}
    store.revoke_document_access("doc-1", "user", "eval")
    assert store._all("SELECT subject_type,subject_id FROM document_acl WHERE doc_id=?", ("doc-1",)) == [
        {"subject_type": "department", "subject_id": "risk"}
    ]
