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
            CREATE TABLE IF NOT EXISTS tenant_users (tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, name TEXT NOT NULL, department_id TEXT, active INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(tenant_id,user_id));
            INSERT OR IGNORE INTO tenant_users SELECT 'default',user_id,name,department_id,active FROM users;
            CREATE TABLE IF NOT EXISTS departments (department_id TEXT PRIMARY KEY, name TEXT NOT NULL, parent_id TEXT);
            CREATE TABLE IF NOT EXISTS documents (doc_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL DEFAULT 'default', title TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS document_acl (doc_id TEXT NOT NULL, subject_type TEXT NOT NULL, subject_id TEXT NOT NULL, PRIMARY KEY(doc_id, subject_type, subject_id));
            CREATE TABLE IF NOT EXISTS research_approval_policies (
              tenant_id TEXT PRIMARY KEY,
              allow_creator_plan INTEGER NOT NULL DEFAULT 1,
              allow_creator_evidence INTEGER NOT NULL DEFAULT 1,
              allow_creator_final INTEGER NOT NULL DEFAULT 1,
              require_distinct_final_approver INTEGER NOT NULL DEFAULT 0,
              timeout_seconds INTEGER NOT NULL DEFAULT 604800,
              timeout_action TEXT NOT NULL DEFAULT 'wait'
            );
            CREATE TABLE IF NOT EXISTS research_approvers (
              tenant_id TEXT NOT NULL,
              department_id TEXT NOT NULL DEFAULT '*',
              user_id TEXT NOT NULL,
              stage TEXT NOT NULL,
              PRIMARY KEY(tenant_id, department_id, user_id, stage)
            );
            """)

    def _all(self, sql, args=()):
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, args).fetchall()]
    def users(self, tenant_id="default"): return self._all("SELECT user_id,name,department_id,active FROM tenant_users WHERE tenant_id=?", (tenant_id,))
    def departments(self, tenant_id="default"): return self._all("SELECT department_id,name,parent_id FROM departments")
    def tenant_documents(self, tenant_id):
        return self._all(
            "SELECT doc_id,tenant_id,title FROM documents WHERE tenant_id=? ORDER BY title,doc_id",
            (tenant_id,),
        )
    def document_acl_entries(self, doc_ids):
        normalized = sorted({str(doc_id) for doc_id in doc_ids if str(doc_id)})
        if not normalized:
            return []
        placeholders = ",".join("?" for _ in normalized)
        return self._all(
            f"SELECT doc_id,subject_type,subject_id FROM document_acl WHERE doc_id IN ({placeholders}) ORDER BY doc_id,subject_type,subject_id",
            tuple(normalized),
        )
    def user_department(self, user_id, tenant_id="default"):
        rows = self._all("SELECT department_id FROM tenant_users WHERE tenant_id=? AND user_id=? AND active=1", (tenant_id,user_id))
        return rows[0].get("department_id") if rows else None
    def upsert_user(self, user_id, name, department_id=None, active=True, tenant_id="default"):
        with sqlite3.connect(self.path) as db: db.execute("INSERT INTO tenant_users VALUES(?,?,?,?,?) ON CONFLICT(tenant_id,user_id) DO UPDATE SET name=excluded.name,department_id=excluded.department_id,active=excluded.active", (tenant_id,user_id,name,department_id,int(active)))
    def upsert_department(self, department_id, name, parent_id=None, tenant_id="default"):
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
    def grant_document_access(self, doc_id, tenant_id, title, subject_type, subject_id):
        """Add one ACL entry without replacing any existing document permissions."""
        if subject_type not in {"all", "user", "department"}:
            raise ValueError(f"unsupported subject_type: {subject_type}")
        with sqlite3.connect(self.path) as db:
            existed = db.execute("SELECT 1 FROM documents WHERE doc_id=?", (doc_id,)).fetchone() is not None
            db.execute(
                "INSERT INTO documents VALUES(?,?,?) ON CONFLICT(doc_id) DO UPDATE SET title=CASE WHEN documents.title='' THEN excluded.title ELSE documents.title END",
                (doc_id, tenant_id, title),
            )
            cursor = db.execute(
                "INSERT OR IGNORE INTO document_acl VALUES(?,?,?)",
                (doc_id, subject_type, subject_id),
            )
            return {"document_created": not existed, "acl_created": cursor.rowcount > 0}
    def revoke_document_access(self, doc_id, subject_type, subject_id, *, remove_orphan_document=False):
        """Remove exactly one ACL entry; optionally clean up a document created for a temporary grant."""
        with sqlite3.connect(self.path) as db:
            db.execute(
                "DELETE FROM document_acl WHERE doc_id=? AND subject_type=? AND subject_id=?",
                (doc_id, subject_type, subject_id),
            )
            if remove_orphan_document:
                db.execute(
                    "DELETE FROM documents WHERE doc_id=? AND NOT EXISTS (SELECT 1 FROM document_acl WHERE doc_id=?)",
                    (doc_id, doc_id),
                )
    def delete_document_acl(self, doc_id):
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM document_acl WHERE doc_id=?", (doc_id,))
            db.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,))
    def allowed_doc_ids(self, user_id, tenant_id):
        docs = self._all("SELECT doc_id FROM documents WHERE tenant_id=?", (tenant_id,))
        if not docs: return set()
        user = self._all("SELECT department_id FROM tenant_users WHERE tenant_id=? AND user_id=? AND active=1", (tenant_id,user_id))
        if not user:return set()
        dept = user[0].get("department_id") if user else None
        rows = self._all("SELECT DISTINCT d.doc_id FROM documents d JOIN document_acl a ON a.doc_id=d.doc_id WHERE d.tenant_id=? AND (a.subject_type='all' OR (a.subject_type='user' AND a.subject_id=?) OR (a.subject_type='department' AND a.subject_id=?))", (tenant_id,user_id,dept or ""))
        return {row["doc_id"] for row in rows}

    def can_access_document(self, user_id, tenant_id, doc_id, *, tenant_admin=False):
        """Strict authorization for document content/download endpoints."""
        documents = self._all(
            "SELECT doc_id FROM documents WHERE doc_id=? AND tenant_id=?",
            (doc_id, tenant_id),
        )
        if not documents:
            return False
        if tenant_admin:
            return bool(self._all("SELECT 1 FROM tenant_users WHERE tenant_id=? AND user_id=? AND active=1", (tenant_id,user_id)))
        allowed = self.allowed_doc_ids_fail_closed(user_id, tenant_id)
        return allowed is not None and doc_id in allowed

    def allowed_doc_ids_fail_closed(self, user_id, tenant_id, *, tenant_admin=False):
        """Permission lookup variant for production callers: database errors deny all."""
        try:
            if not self._all('SELECT 1 FROM tenant_users WHERE tenant_id=? AND user_id=? AND active=1',(tenant_id,user_id)):return set()
            if tenant_admin:
                return {row["doc_id"] for row in self.tenant_documents(tenant_id)}
            return self.allowed_doc_ids(user_id, tenant_id)
        except Exception:
            return set()

    def research_approval_policy(self, tenant_id):
        rows = self._all("SELECT * FROM research_approval_policies WHERE tenant_id=?", (tenant_id,))
        if not rows:
            return {"tenant_id": tenant_id, "allow_creator_plan": True, "allow_creator_evidence": True, "allow_creator_final": True, "require_distinct_final_approver": False, "timeout_seconds": 604800, "timeout_action": "wait"}
        row = rows[0]
        for key in ("allow_creator_plan", "allow_creator_evidence", "allow_creator_final", "require_distinct_final_approver"):
            row[key] = bool(row[key])
        return row

    def set_research_approval_policy(self, tenant_id, **values):
        current = self.research_approval_policy(tenant_id)
        current.update({key: value for key, value in values.items() if value is not None})
        if current["timeout_action"] not in {"wait", "cancel"}: raise ValueError("unsupported timeout_action")
        with sqlite3.connect(self.path) as db:
            db.execute("""INSERT INTO research_approval_policies VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(tenant_id) DO UPDATE SET allow_creator_plan=excluded.allow_creator_plan,
            allow_creator_evidence=excluded.allow_creator_evidence,allow_creator_final=excluded.allow_creator_final,
            require_distinct_final_approver=excluded.require_distinct_final_approver,
            timeout_seconds=excluded.timeout_seconds,timeout_action=excluded.timeout_action""",
            (tenant_id, int(current["allow_creator_plan"]), int(current["allow_creator_evidence"]), int(current["allow_creator_final"]), int(current["require_distinct_final_approver"]), int(current["timeout_seconds"]), current["timeout_action"]))
        return self.research_approval_policy(tenant_id)

    def research_approvers(self, tenant_id):
        return self._all("SELECT tenant_id,department_id,user_id,stage FROM research_approvers WHERE tenant_id=? ORDER BY department_id,user_id,stage", (tenant_id,))

    def set_research_approver(self, tenant_id, department_id, user_id, stage, enabled=True):
        if stage not in {"plan", "scope_change", "evidence_review", "final_report", "*"}: raise ValueError("unsupported approval stage")
        with sqlite3.connect(self.path) as db:
            if enabled:
                db.execute("INSERT OR IGNORE INTO research_approvers VALUES(?,?,?,?)", (tenant_id, department_id or "*", user_id, stage))
            else:
                db.execute("DELETE FROM research_approvers WHERE tenant_id=? AND department_id=? AND user_id=? AND stage=?", (tenant_id, department_id or "*", user_id, stage))

    def can_approve_research(self, *, tenant_id, creator_user_id, creator_department_id, actor_user_id, stage, actor_roles=()):
        if "admin" in set(actor_roles): return True, "tenant_admin"
        policy = self.research_approval_policy(tenant_id)
        creator_rule = {"plan": "allow_creator_plan", "scope_change": "allow_creator_plan", "evidence_review": "allow_creator_evidence", "final_report": "allow_creator_final"}.get(stage, "allow_creator_plan")
        if actor_user_id == creator_user_id:
            if stage == "final_report" and policy["require_distinct_final_approver"]: return False, "distinct_final_approver_required"
            if policy[creator_rule]: return True, "creator_policy"
        rows = self._all("""SELECT 1 FROM research_approvers WHERE tenant_id=? AND user_id=?
          AND department_id IN ('*', ?) AND stage IN ('*', ?) LIMIT 1""", (tenant_id, actor_user_id, creator_department_id or "", stage))
        return (True, "delegated_approver") if rows else (False, "research_approval_permission_required")


def create_permission_store():
    database_url = os.getenv("DATABASE_URL", "").strip()
    backend = os.getenv("AUTHZ_STORE_BACKEND", "postgres" if database_url else "sqlite").lower()
    if backend == "postgres":
        from .postgres_store import PostgresPermissionStore
        return PostgresPermissionStore(database_url)
    return PermissionStore()


permission_store = create_permission_store()
