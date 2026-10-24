from __future__ import annotations

import psycopg
from psycopg.rows import dict_row


class PostgresPermissionStore:
    def __init__(self, dsn: str):
        if not dsn:
            raise ValueError("DATABASE_URL is required")
        self.dsn = dsn

    def _all(self, sql, args=()):
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn, conn.cursor() as cur:
            cur.execute(sql, args)
            return list(cur.fetchall())

    def users(self, tenant_id="default"):
        return self._all("SELECT user_id,name,department_id,active FROM users WHERE tenant_id=%s ORDER BY name,user_id", (tenant_id,))

    def departments(self, tenant_id="default"):
        return self._all("SELECT department_id,name,parent_id FROM departments WHERE tenant_id=%s ORDER BY name,department_id", (tenant_id,))

    def tenant_documents(self, tenant_id):
        return self._all("SELECT doc_id,tenant_id,title FROM documents WHERE tenant_id=%s AND deleted_at IS NULL ORDER BY title,doc_id", (tenant_id,))

    def document_acl_entries(self, doc_ids):
        ids = sorted({str(value) for value in doc_ids if str(value)})
        if not ids:
            return []
        return self._all("SELECT doc_id,subject_type,subject_id FROM document_acl WHERE doc_id=ANY(%s) ORDER BY doc_id,subject_type,subject_id", (ids,))

    def user_department(self, user_id, tenant_id="default"):
        rows = self._all("SELECT department_id FROM users WHERE tenant_id=%s AND user_id=%s AND active=TRUE", (tenant_id, user_id))
        return rows[0].get("department_id") if rows else None

    def upsert_user(self, user_id, name, department_id=None, active=True, tenant_id="default"):
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("""INSERT INTO users(tenant_id,user_id,name,department_id,active) VALUES(%s,%s,%s,%s,%s)
              ON CONFLICT(tenant_id,user_id) DO UPDATE SET name=EXCLUDED.name,department_id=EXCLUDED.department_id,
              active=EXCLUDED.active,version=users.version+1,updated_at=NOW()""", (tenant_id,user_id,name,department_id,active))

    def upsert_department(self, department_id, name, parent_id=None, tenant_id="default"):
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("""INSERT INTO departments(tenant_id,department_id,name,parent_id) VALUES(%s,%s,%s,%s)
              ON CONFLICT(tenant_id,department_id) DO UPDATE SET name=EXCLUDED.name,parent_id=EXCLUDED.parent_id,updated_at=NOW()""",
              (tenant_id,department_id,name,parent_id))

    @staticmethod
    def _entries(visibility, subject_ids):
        return [("all", "*")] if visibility == "all" else [("user" if visibility == "users" else "department", str(value)) for value in subject_ids]

    def set_document_acl(self, doc_id, tenant_id, title, visibility, subject_ids=()):
        self.set_document_acl_entries(doc_id, tenant_id, title, self._entries(visibility, subject_ids))

    def set_document_acl_entries(self, doc_id, tenant_id, title, entries):
        normalized = {(str(kind), str(subject)) for kind,subject in entries if kind in {"all","user","department"} and str(subject)}
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("""INSERT INTO documents(tenant_id,doc_id,title,status) VALUES(%s,%s,%s,'active')
              ON CONFLICT(tenant_id,doc_id) DO UPDATE SET title=EXCLUDED.title,permission_version=documents.permission_version+1,updated_at=NOW()""", (tenant_id,doc_id,title))
            cur.execute("DELETE FROM document_acl WHERE tenant_id=%s AND doc_id=%s", (tenant_id,doc_id))
            cur.executemany("INSERT INTO document_acl(tenant_id,doc_id,subject_type,subject_id) VALUES(%s,%s,%s,%s)", [(tenant_id,doc_id,k,s) for k,s in sorted(normalized)])

    def grant_document_access(self, doc_id, tenant_id, title, subject_type, subject_id):
        if subject_type not in {"all","user","department"}: raise ValueError(f"unsupported subject_type: {subject_type}")
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 FROM documents WHERE tenant_id=%s AND doc_id=%s", (tenant_id,doc_id)); existed=cur.fetchone() is not None
            cur.execute("""INSERT INTO documents(tenant_id,doc_id,title,status) VALUES(%s,%s,%s,'active')
              ON CONFLICT(tenant_id,doc_id) DO UPDATE SET title=CASE WHEN documents.title='' THEN EXCLUDED.title ELSE documents.title END,permission_version=documents.permission_version+1,updated_at=NOW()""", (tenant_id,doc_id,title))
            cur.execute("""INSERT INTO document_acl(tenant_id,doc_id,subject_type,subject_id) VALUES(%s,%s,%s,%s)
              ON CONFLICT DO NOTHING""", (tenant_id,doc_id,subject_type,subject_id)); created=cur.rowcount>0
        return {"document_created": not existed,"acl_created": created}

    def revoke_document_access(self, doc_id, subject_type, subject_id, *, remove_orphan_document=False, tenant_id="default"):
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM document_acl WHERE tenant_id=%s AND doc_id=%s AND subject_type=%s AND subject_id=%s", (tenant_id,doc_id,subject_type,subject_id))
            cur.execute("UPDATE documents SET permission_version=permission_version+1,updated_at=NOW() WHERE tenant_id=%s AND doc_id=%s", (tenant_id,doc_id))
            if remove_orphan_document:
                cur.execute("DELETE FROM documents d WHERE tenant_id=%s AND doc_id=%s AND NOT EXISTS(SELECT 1 FROM document_acl a WHERE a.tenant_id=d.tenant_id AND a.doc_id=d.doc_id)", (tenant_id,doc_id))

    def delete_document_acl(self, doc_id, tenant_id="default"):
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM document_acl WHERE tenant_id=%s AND doc_id=%s", (tenant_id,doc_id))

    def allowed_doc_ids(self, user_id, tenant_id):
        docs=self._all("SELECT doc_id FROM documents WHERE tenant_id=%s AND deleted_at IS NULL",(tenant_id,))
        if not docs:return set()
        if not self._all('SELECT 1 FROM users WHERE tenant_id=%s AND user_id=%s AND active',(tenant_id,user_id)):return set()
        dept=self.user_department(user_id,tenant_id)
        rows=self._all("""SELECT DISTINCT d.doc_id FROM documents d JOIN document_acl a
          ON a.tenant_id=d.tenant_id AND a.doc_id=d.doc_id WHERE d.tenant_id=%s AND d.deleted_at IS NULL
          AND (a.subject_type='all' OR (a.subject_type='user' AND a.subject_id=%s)
          OR (a.subject_type='department' AND a.subject_id=%s))""",(tenant_id,user_id,dept or ""))
        return {row["doc_id"] for row in rows}

    def allowed_doc_ids_fail_closed(self,user_id,tenant_id,*,tenant_admin=False):
        try:
            if not self._all('SELECT 1 FROM users WHERE tenant_id=%s AND user_id=%s AND active',(tenant_id,user_id)):return set()
            if tenant_admin:
                return {row["doc_id"] for row in self.tenant_documents(tenant_id)}
            return self.allowed_doc_ids(user_id,tenant_id)
        except Exception: return set()

    def can_access_document(self,user_id,tenant_id,doc_id,*,tenant_admin=False):
        rows=self._all("SELECT 1 FROM documents WHERE tenant_id=%s AND doc_id=%s AND deleted_at IS NULL",(tenant_id,doc_id))
        if not rows:return False
        return doc_id in self.allowed_doc_ids_fail_closed(user_id,tenant_id,tenant_admin=tenant_admin)

    def research_approval_policy(self,tenant_id):
        rows=self._all("SELECT * FROM research_approval_policies WHERE tenant_id=%s",(tenant_id,))
        return rows[0] if rows else {"tenant_id":tenant_id,"allow_creator_plan":True,"allow_creator_evidence":True,"allow_creator_final":True,"require_distinct_final_approver":False,"timeout_seconds":604800,"timeout_action":"wait"}

    def set_research_approval_policy(self,tenant_id,**values):
        current=self.research_approval_policy(tenant_id);current.update({k:v for k,v in values.items() if v is not None})
        if current["timeout_action"] not in {"wait","cancel"}:raise ValueError("unsupported timeout_action")
        with psycopg.connect(self.dsn) as conn,conn.cursor() as cur:
            cur.execute("""INSERT INTO research_approval_policies VALUES(%s,%s,%s,%s,%s,%s,%s)
             ON CONFLICT(tenant_id) DO UPDATE SET allow_creator_plan=EXCLUDED.allow_creator_plan,
             allow_creator_evidence=EXCLUDED.allow_creator_evidence,allow_creator_final=EXCLUDED.allow_creator_final,
             require_distinct_final_approver=EXCLUDED.require_distinct_final_approver,
             timeout_seconds=EXCLUDED.timeout_seconds,timeout_action=EXCLUDED.timeout_action""",
             (tenant_id,current["allow_creator_plan"],current["allow_creator_evidence"],current["allow_creator_final"],current["require_distinct_final_approver"],current["timeout_seconds"],current["timeout_action"]))
        return self.research_approval_policy(tenant_id)

    def research_approvers(self,tenant_id):
        return self._all("SELECT tenant_id,department_id,user_id,stage FROM research_approvers WHERE tenant_id=%s ORDER BY department_id,user_id,stage",(tenant_id,))

    def set_research_approver(self,tenant_id,department_id,user_id,stage,enabled=True):
        if stage not in {"plan","scope_change","evidence_review","final_report","*"}:raise ValueError("unsupported approval stage")
        with psycopg.connect(self.dsn) as conn,conn.cursor() as cur:
            if enabled:cur.execute("INSERT INTO research_approvers VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",(tenant_id,department_id or "*",user_id,stage))
            else:cur.execute("DELETE FROM research_approvers WHERE tenant_id=%s AND department_id=%s AND user_id=%s AND stage=%s",(tenant_id,department_id or "*",user_id,stage))

    def can_approve_research(self,*,tenant_id,creator_user_id,creator_department_id,actor_user_id,stage,actor_roles=()):
        if "admin" in set(actor_roles):return True,"tenant_admin"
        policy=self.research_approval_policy(tenant_id);rule={"plan":"allow_creator_plan","scope_change":"allow_creator_plan","evidence_review":"allow_creator_evidence","final_report":"allow_creator_final"}.get(stage,"allow_creator_plan")
        if actor_user_id==creator_user_id:
            if stage=="final_report" and policy["require_distinct_final_approver"]:return False,"distinct_final_approver_required"
            if policy[rule]:return True,"creator_policy"
        rows=self._all("SELECT 1 FROM research_approvers WHERE tenant_id=%s AND user_id=%s AND department_id IN('*',%s) AND stage IN('*',%s) LIMIT 1",(tenant_id,actor_user_id,creator_department_id or "",stage))
        return (True,"delegated_approver") if rows else (False,"research_approval_permission_required")
