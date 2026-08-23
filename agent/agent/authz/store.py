from __future__ import annotations

import os
import sqlite3
from pathlib import Path


class PermissionStore:
    def __init__(self, path: str | None = None):
        self.path = path or os.getenv("AUTHZ_DB_PATH", str(Path(".tmp") / "authz.sqlite3"))
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS users (user_id TEXT PRIMARY KEY, name TEXT NOT NULL, department_id TEXT, active INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS departments (department_id TEXT PRIMARY KEY, name TEXT NOT NULL, parent_id TEXT);
            CREATE TABLE IF NOT EXISTS documents (doc_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL DEFAULT 'default', title TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS document_acl (doc_id TEXT NOT NULL, subject_type TEXT NOT NULL, subject_id TEXT NOT NULL, PRIMARY KEY(doc_id, subject_type, subject_id));
            """)

    def _all(self, sql, args=()):
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, args).fetchall()]
    def users(self): return self._all("SELECT user_id,name,department_id,active FROM users")
    def departments(self): return self._all("SELECT department_id,name,parent_id FROM departments")
    def user_department(self, user_id):
        rows = self._all("SELECT department_id FROM users WHERE user_id=? AND active=1", (user_id,))
        return rows[0].get("department_id") if rows else None
    def upsert_user(self, user_id, name, department_id=None, active=True):
        with sqlite3.connect(self.path) as db: db.execute("INSERT INTO users VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name,department_id=excluded.department_id,active=excluded.active", (user_id,name,department_id,int(active)))
    def upsert_department(self, department_id, name, parent_id=None):
        with sqlite3.connect(self.path) as db: db.execute("INSERT INTO departments VALUES(?,?,?) ON CONFLICT(department_id) DO UPDATE SET name=excluded.name,parent_id=excluded.parent_id", (department_id,name,parent_id))
    def set_document_acl(self, doc_id, tenant_id, title, visibility, subject_ids=()):
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO documents VALUES(?,?,?) ON CONFLICT(doc_id) DO UPDATE SET tenant_id=excluded.tenant_id,title=excluded.title", (doc_id,tenant_id,title))
            db.execute("DELETE FROM document_acl WHERE doc_id=?", (doc_id,))
            if visibility == "all": db.execute("INSERT INTO document_acl VALUES(?,?,?)", (doc_id,"all","*"))
            else:
                kind = "user" if visibility == "users" else "department"
                db.executemany("INSERT INTO document_acl VALUES(?,?,?)", [(doc_id,kind,str(x)) for x in subject_ids])
    def set_document_acl_entries(self, doc_id, tenant_id, title, entries):
        """Atomically replace a document ACL with mixed user/department entries."""
        normalized = {(str(kind), str(subject)) for kind, subject in entries if kind in {"all", "user", "department"} and str(subject)}
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO documents VALUES(?,?,?) ON CONFLICT(doc_id) DO UPDATE SET tenant_id=excluded.tenant_id,title=excluded.title", (doc_id,tenant_id,title))
            db.execute("DELETE FROM document_acl WHERE doc_id=?", (doc_id,))
            db.executemany("INSERT INTO document_acl VALUES(?,?,?)", [(doc_id,kind,subject) for kind,subject in sorted(normalized)])
    def delete_document_acl(self, doc_id):
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM document_acl WHERE doc_id=?", (doc_id,))
            db.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,))
    def allowed_doc_ids(self, user_id, tenant_id):
        docs = self._all("SELECT doc_id FROM documents WHERE tenant_id=?", (tenant_id,))
        if not docs: return None  # compatibility until documents are registered in ACL store
        user = self._all("SELECT department_id FROM users WHERE user_id=? AND active=1", (user_id,))
        dept = user[0].get("department_id") if user else None
        rows = self._all("SELECT DISTINCT d.doc_id FROM documents d JOIN document_acl a ON a.doc_id=d.doc_id WHERE d.tenant_id=? AND (a.subject_type='all' OR (a.subject_type='user' AND a.subject_id=?) OR (a.subject_type='department' AND a.subject_id=?))", (tenant_id,user_id,dept or ""))
        return {row["doc_id"] for row in rows}

    def allowed_doc_ids_fail_closed(self, user_id, tenant_id):
        """Permission lookup variant for production callers: database errors deny all."""
        try:
            return self.allowed_doc_ids(user_id, tenant_id)
        except Exception:
            return set()


permission_store = PermissionStore()
