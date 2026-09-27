from __future__ import annotations

import json
import math
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from .long_term import LongTermMemoryStore, MemoryNamespace


class PostgresLongTermMemoryStore:
    """Production memory adapter preserving the SQLite store contract."""
    _embed = staticmethod(LongTermMemoryStore._embed)
    _cosine = staticmethod(LongTermMemoryStore._cosine)
    extract_facts = staticmethod(LongTermMemoryStore.extract_facts)

    def __init__(self, dsn: str): self.dsn=dsn
    def _connect(self): return psycopg.connect(self.dsn,row_factory=dict_row)
    def remember(self,namespace,content,fact_key=None,category="general",tier="fact",importance=.7,confidence=.8,expires_at=None):
        import hashlib
        key=fact_key or f"fact.{hashlib.sha1(content.encode()).hexdigest()[:16]}";embedding=json.dumps(self._embed(content))
        with self._connect() as conn,conn.cursor() as cur:
            cur.execute("""INSERT INTO memory_facts(tenant_id,user_id,session_id,fact_key,content,category,tier,importance,confidence,embedding_json,expires_at)
              VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s) ON CONFLICT(tenant_id,user_id,fact_key)
              DO UPDATE SET content=EXCLUDED.content,category=EXCLUDED.category,tier=EXCLUDED.tier,
              importance=EXCLUDED.importance,confidence=EXCLUDED.confidence,embedding_json=EXCLUDED.embedding_json,
              status='active',version=memory_facts.version+1,updated_at=NOW(),expires_at=EXCLUDED.expires_at RETURNING id""",
              (namespace.tenant_id,namespace.user_id,namespace.session_id,key,content,category,tier,importance,confidence,embedding,expires_at));return int(cur.fetchone()["id"])
    def remember_turn(self,namespace,user_text):return [self.remember(namespace,**fact) for fact in self.extract_facts(user_text)]
    def list_facts(self,namespace,include_inactive=False):
        sql="SELECT * FROM memory_facts WHERE tenant_id=%s AND user_id=%s";args=[namespace.tenant_id,namespace.user_id]
        if not include_inactive:sql+=" AND status='active' AND (expires_at IS NULL OR expires_at>NOW())"
        sql+=" ORDER BY importance DESC,updated_at DESC"
        with self._connect() as conn,conn.cursor() as cur:cur.execute(sql,args);return list(cur.fetchall())
    def get_profile(self,namespace):
        profile={"roles":[],"preferences":[],"metrics":[]};mapping={"role":"roles","preference":"preferences","metric":"metrics"}
        for row in self.list_facts(namespace):
            if row["category"] in mapping:profile[mapping[row["category"]]].append(row["content"])
        return profile
    def recall(self,namespace,query,top_k=5):
        vector=self._embed(query);now=datetime.now(timezone.utc);scored=[]
        for row in self.list_facts(namespace):
            updated=row["updated_at"] if isinstance(row["updated_at"],datetime) else datetime.fromisoformat(str(row["updated_at"]));age=max(0,(now-updated).total_seconds()/86400)
            stored=row["embedding_json"] if isinstance(row["embedding_json"],list) else json.loads(row["embedding_json"])
            score=.72*self._cosine(vector,stored)+.2*row["importance"]+.08*math.exp(-age/180);scored.append((score,row))
        selected=sorted(scored,key=lambda x:x[0],reverse=True)[:top_k];ids=[row["id"] for _,row in selected]
        if ids:
            with self._connect() as conn,conn.cursor() as cur:cur.execute("UPDATE memory_facts SET access_count=access_count+1,last_accessed_at=NOW() WHERE id=ANY(%s)",(ids,))
        return [{**dict(row),"score":round(score,6)} for score,row in selected]
    def forget(self,namespace,fact_id):
        with self._connect() as conn,conn.cursor() as cur:cur.execute("UPDATE memory_facts SET status='forgotten',updated_at=NOW() WHERE id=%s AND tenant_id=%s AND user_id=%s",(fact_id,namespace.tenant_id,namespace.user_id));return cur.rowcount
    def cleanup_expired(self):
        with self._connect() as conn,conn.cursor() as cur:cur.execute("UPDATE memory_facts SET status='expired',updated_at=NOW() WHERE status='active' AND expires_at IS NOT NULL AND expires_at<=NOW()");return cur.rowcount
    def save_summary(self,namespace,summary,message_count):
        with self._connect() as conn,conn.cursor() as cur:cur.execute("""INSERT INTO session_summaries(tenant_id,user_id,session_id,summary,message_count) VALUES(%s,%s,%s,%s,%s)
          ON CONFLICT(tenant_id,user_id,session_id) DO UPDATE SET summary=EXCLUDED.summary,message_count=EXCLUDED.message_count,updated_at=NOW()""",(namespace.tenant_id,namespace.user_id,namespace.session_id,summary,message_count))
    def get_summary(self,namespace):
        with self._connect() as conn,conn.cursor() as cur:cur.execute("SELECT summary FROM session_summaries WHERE tenant_id=%s AND user_id=%s AND session_id=%s",(namespace.tenant_id,namespace.user_id,namespace.session_id));row=cur.fetchone();return row["summary"] if row else ""
    def clear_session(self,namespace):
        with self._connect() as conn,conn.cursor() as cur:cur.execute("DELETE FROM session_summaries WHERE tenant_id=%s AND user_id=%s AND session_id=%s",(namespace.tenant_id,namespace.user_id,namespace.session_id))
