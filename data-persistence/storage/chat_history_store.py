import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DB_DIR / "chat_history.db"


class ChatHistoryStore:
    """SQLite chat history isolated by tenant, user and session."""

    def __init__(self, db_path: str = None):
        self.db_path = db_path or str(DB_PATH)
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS chat_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trace_id TEXT NOT NULL UNIQUE,
                    session_id TEXT,
                    user_query TEXT NOT NULL,
                    assistant_answer TEXT,
                    status TEXT NOT NULL,
                    latency_ms INTEGER,
                    timestamp TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    user_id TEXT NOT NULL DEFAULT 'anonymous'
                )
            """)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(chat_history)")}
            if "tenant_id" not in columns:
                conn.execute("ALTER TABLE chat_history ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default'")
            if "user_id" not in columns:
                conn.execute("ALTER TABLE chat_history ADD COLUMN user_id TEXT NOT NULL DEFAULT 'anonymous'")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_owner_session "
                "ON chat_history(tenant_id,user_id,session_id)"
            )
            conn.commit()

    def add_record(
        self,
        trace_id: str,
        user_query: str,
        assistant_answer: str,
        status: str,
        latency_ms: int,
        session_id: str = None,
        timestamp: str = None,
        tenant_id: str = "default",
        user_id: str = "anonymous",
    ) -> None:
        timestamp = timestamp or datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """INSERT INTO chat_history
                   (trace_id,session_id,user_query,assistant_answer,status,latency_ms,
                    timestamp,tenant_id,user_id) VALUES (?,?,?,?,?,?,?,?,?)""",
                (trace_id, session_id, user_query, assistant_answer, status, latency_ms,
                 timestamp, tenant_id, user_id),
            )
            conn.commit()

    def get_records(
        self, limit: int = 50, *, tenant_id: str | None = None, user_id: str | None = None
    ) -> list[dict]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if tenant_id is not None and user_id is not None:
                cursor = conn.execute(
                    """SELECT * FROM chat_history WHERE tenant_id=? AND user_id=?
                       ORDER BY id DESC LIMIT ?""", (tenant_id, user_id, limit)
                )
            else:
                cursor = conn.execute(
                    "SELECT * FROM chat_history ORDER BY id DESC LIMIT ?", (limit,)
                )
            return [dict(row) for row in cursor.fetchall()]

    def get_session_records(
        self, session_id: str, limit: int = 50, *, tenant_id: str = "default",
        user_id: str = "anonymous"
    ) -> list[dict]:
        if not session_id:
            return []
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                """SELECT * FROM chat_history WHERE tenant_id=? AND user_id=? AND session_id=?
                   ORDER BY id ASC LIMIT ?""",
                (tenant_id, user_id, session_id, limit),
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_session_messages(
        self, session_id: str, limit: int = 10, *, tenant_id: str = "default",
        user_id: str = "anonymous"
    ) -> list[dict[str, str]]:
        records = self.get_session_records(
            session_id, limit=limit, tenant_id=tenant_id, user_id=user_id
        )
        messages = []
        for record in records:
            if record.get("user_query"):
                messages.append({"role": "user", "content": record["user_query"]})
            if record.get("assistant_answer"):
                messages.append({"role": "assistant", "content": record["assistant_answer"]})
        return messages[-limit:]

    def clear_session(
        self, session_id: str, *, tenant_id: str = "default", user_id: str = "anonymous"
    ) -> None:
        if not session_id:
            return
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "DELETE FROM chat_history WHERE tenant_id=? AND user_id=? AND session_id=?",
                (tenant_id, user_id, session_id),
            )
            conn.commit()
