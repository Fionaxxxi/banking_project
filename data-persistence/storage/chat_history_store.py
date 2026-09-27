import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "chat_history.db"


class ChatHistoryStore:
    """SQLite development adapter isolated by tenant, user and session."""
    def __init__(self, db_path: str = None):
        self.db_path = db_path or str(DB_PATH); os.makedirs(os.path.dirname(self.db_path), exist_ok=True); self._init_db()
    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS chat_history(id INTEGER PRIMARY KEY AUTOINCREMENT,
              trace_id TEXT NOT NULL UNIQUE,session_id TEXT,user_query TEXT NOT NULL,assistant_answer TEXT,
              status TEXT NOT NULL,latency_ms INTEGER,timestamp TEXT NOT NULL,tenant_id TEXT NOT NULL DEFAULT 'default',
              user_id TEXT NOT NULL DEFAULT 'anonymous')""")
            columns={row[1] for row in conn.execute("PRAGMA table_info(chat_history)")}
            if "tenant_id" not in columns: conn.execute("ALTER TABLE chat_history ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default'")
            if "user_id" not in columns: conn.execute("ALTER TABLE chat_history ADD COLUMN user_id TEXT NOT NULL DEFAULT 'anonymous'")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_owner_session ON chat_history(tenant_id,user_id,session_id)")
    def add_record(self,trace_id,user_query,assistant_answer,status,latency_ms,session_id=None,timestamp=None,tenant_id="default",user_id="anonymous"):
        timestamp=timestamp or datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.db_path) as conn: conn.execute("INSERT INTO chat_history(trace_id,session_id,user_query,assistant_answer,status,latency_ms,timestamp,tenant_id,user_id) VALUES(?,?,?,?,?,?,?,?,?)",(trace_id,session_id,user_query,assistant_answer,status,latency_ms,timestamp,tenant_id,user_id))
    def get_records(self,limit=50,*,tenant_id=None,user_id=None):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory=sqlite3.Row
            rows=conn.execute("SELECT * FROM chat_history WHERE tenant_id=? AND user_id=? ORDER BY id DESC LIMIT ?",(tenant_id,user_id,limit)).fetchall() if tenant_id is not None and user_id is not None else conn.execute("SELECT * FROM chat_history ORDER BY id DESC LIMIT ?",(limit,)).fetchall()
            return [dict(row) for row in rows]
    def get_session_records(self,session_id,limit=50,*,tenant_id="default",user_id="anonymous"):
        if not session_id:return []
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory=sqlite3.Row;return [dict(row) for row in conn.execute("SELECT * FROM chat_history WHERE tenant_id=? AND user_id=? AND session_id=? ORDER BY id ASC LIMIT ?",(tenant_id,user_id,session_id,limit)).fetchall()]
    def get_session_messages(self,session_id,limit=10,*,tenant_id="default",user_id="anonymous"):
        messages=[]
        for row in self.get_session_records(session_id,limit=limit,tenant_id=tenant_id,user_id=user_id):
            if row.get("user_query"):messages.append({"role":"user","content":row["user_query"]})
            if row.get("assistant_answer"):messages.append({"role":"assistant","content":row["assistant_answer"]})
        return messages[-limit:]
    def clear_session(self,session_id,*,tenant_id="default",user_id="anonymous"):
        if session_id:
            with sqlite3.connect(self.db_path) as conn:conn.execute("DELETE FROM chat_history WHERE tenant_id=? AND user_id=? AND session_id=?",(tenant_id,user_id,session_id))


class PostgresChatHistoryStore:
    """Production chat/audit history shared by all API instances."""
    def __init__(self,database_url):self.database_url=database_url
    def add_record(self,trace_id,user_query,assistant_answer,status,latency_ms,session_id=None,timestamp=None,tenant_id="default",user_id="anonymous"):
        import psycopg
        with psycopg.connect(self.database_url) as conn,conn.cursor() as cur:cur.execute("""INSERT INTO chat_history(trace_id,session_id,user_query,assistant_answer,status,latency_ms,created_at,tenant_id,user_id) VALUES(%s,%s,%s,%s,%s,%s,COALESCE(%s::timestamptz,NOW()),%s,%s) ON CONFLICT(trace_id) DO NOTHING""",(trace_id,session_id,user_query,assistant_answer,status,latency_ms,timestamp,tenant_id,user_id))
    def get_records(self,limit=50,*,tenant_id=None,user_id=None):
        import psycopg
        from psycopg.rows import dict_row
        sql="SELECT *,created_at AS timestamp FROM chat_history";args=[]
        if tenant_id is not None and user_id is not None:sql+=" WHERE tenant_id=%s AND user_id=%s";args.extend((tenant_id,user_id))
        sql+=" ORDER BY id DESC LIMIT %s";args.append(limit)
        with psycopg.connect(self.database_url,row_factory=dict_row) as conn,conn.cursor() as cur:cur.execute(sql,args);return list(cur.fetchall())
    def get_session_records(self,session_id,limit=50,*,tenant_id="default",user_id="anonymous"):
        if not session_id:return []
        import psycopg
        from psycopg.rows import dict_row
        with psycopg.connect(self.database_url,row_factory=dict_row) as conn,conn.cursor() as cur:cur.execute("SELECT *,created_at AS timestamp FROM chat_history WHERE tenant_id=%s AND user_id=%s AND session_id=%s ORDER BY id ASC LIMIT %s",(tenant_id,user_id,session_id,limit));return list(cur.fetchall())
    def get_session_messages(self,session_id,limit=10,*,tenant_id="default",user_id="anonymous"):
        messages=[]
        for row in self.get_session_records(session_id,limit=limit,tenant_id=tenant_id,user_id=user_id):
            if row.get("user_query"):messages.append({"role":"user","content":row["user_query"]})
            if row.get("assistant_answer"):messages.append({"role":"assistant","content":row["assistant_answer"]})
        return messages[-limit:]
    def clear_session(self,session_id,*,tenant_id="default",user_id="anonymous"):
        if session_id:
            import psycopg
            with psycopg.connect(self.database_url) as conn,conn.cursor() as cur:cur.execute("DELETE FROM chat_history WHERE tenant_id=%s AND user_id=%s AND session_id=%s",(tenant_id,user_id,session_id))


def create_chat_history_store():
    database_url=os.getenv("DATABASE_URL","").strip();backend=os.getenv("CHAT_STORE_BACKEND","postgres" if database_url else "sqlite").lower()
    return PostgresChatHistoryStore(database_url) if backend=="postgres" else ChatHistoryStore()
