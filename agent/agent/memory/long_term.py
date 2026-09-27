from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Iterable


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class MemoryNamespace:
    tenant_id: str
    user_id: str
    session_id: str = ""

    @property
    def key(self) -> str:
        return f"{self.tenant_id}:{self.user_id}:{self.session_id}"


def summarize_messages(messages: Iterable[dict[str, Any]], max_chars: int = 1800) -> str:
    lines = []
    for message in messages:
        role = "用户" if message.get("role") == "user" else "助手"
        text = str(message.get("content", "")).strip()
        if text:
            lines.append(f"{role}: {text}")
    result = "\n".join(lines)
    return result if len(result) <= max_chars else result[: max_chars - 1] + "…"


class LongTermMemoryStore:
    """SQLite-backed profile, semantic facts, summaries and forgetting."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        root = Path(__file__).resolve().parents[3]
        self.db_path = Path(db_path or root / "data-persistence" / "data" / "agent_memory.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS memory_facts(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
              session_id TEXT NOT NULL DEFAULT '', fact_key TEXT NOT NULL,
              content TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'general',
              tier TEXT NOT NULL DEFAULT 'fact', importance REAL NOT NULL DEFAULT .5,
              confidence REAL NOT NULL DEFAULT .8, embedding_json TEXT NOT NULL DEFAULT '[]',
              status TEXT NOT NULL DEFAULT 'active', version INTEGER NOT NULL DEFAULT 1,
              access_count INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL, last_accessed_at TEXT, expires_at TEXT,
              UNIQUE(tenant_id,user_id,fact_key)
            );
            CREATE INDEX IF NOT EXISTS idx_memory_owner
              ON memory_facts(tenant_id,user_id,status);
            CREATE TABLE IF NOT EXISTS session_summaries(
              tenant_id TEXT NOT NULL,user_id TEXT NOT NULL,session_id TEXT NOT NULL,
              summary TEXT NOT NULL,message_count INTEGER NOT NULL DEFAULT 0,
              updated_at TEXT NOT NULL,PRIMARY KEY(tenant_id,user_id,session_id)
            );
            """)

    @staticmethod
    def _embed(text: str, dimensions: int = 128) -> list[float]:
        vector = [0.0] * dimensions
        for token in re.findall(r"[\w\u4e00-\u9fff]+", text.lower()):
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            vector[int.from_bytes(digest[:4], "big") % dimensions] += 1 if digest[4] % 2 else -1
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    @staticmethod
    def _cosine(left: list[float], right: list[float]) -> float:
        if not left or len(left) != len(right):
            return 0.0
        return sum(a * b for a, b in zip(left, right))

    @staticmethod
    def extract_facts(text: str) -> list[dict[str, Any]]:
        rules = (
            (r"(?:我的岗位|我是|我担任)\s*(?:是|为)?\s*([^，。；;\n]{2,30})", "role", .95),
            (r"(?:我偏好|我喜欢|请优先|回答时请)\s*([^。；;\n]{2,80})", "preference", .85),
            (r"(?:我常用|我关注|重点关注)\s*(?:的指标)?\s*([^。；;\n]{2,100})", "metric", .9),
            (r"请记住[：:]?\s*([^。；;\n]{2,160})", "explicit", 1.0),
        )
        result = {}
        for pattern, category, importance in rules:
            for match in re.finditer(pattern, text, re.I):
                value = match.group(1).strip(" ，,:：")
                if not value:
                    continue
                key = f"profile.{category}" if category != "explicit" else f"fact.{hashlib.sha1(value.encode()).hexdigest()[:12]}"
                result[key] = dict(fact_key=key, content=value, category=category,
                                   importance=importance, confidence=.9)
        return list(result.values())

    def remember(self, namespace: MemoryNamespace, content: str, fact_key: str | None = None,
                 category: str = "general", tier: str = "fact", importance: float = .7,
                 confidence: float = .8, expires_at: datetime | None = None) -> int:
        key = fact_key or f"fact.{hashlib.sha1(content.encode()).hexdigest()[:16]}"
        now = _now().isoformat()
        embedding = json.dumps(self._embed(content))
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT id,version FROM memory_facts WHERE tenant_id=? AND user_id=? AND fact_key=?",
                (namespace.tenant_id, namespace.user_id, key)).fetchone()
            if row:
                conn.execute("""UPDATE memory_facts SET content=?,category=?,tier=?,importance=?,
                  confidence=?,embedding_json=?,status='active',version=?,updated_at=?,expires_at=?
                  WHERE id=?""", (content, category, tier, importance, confidence, embedding,
                                  row["version"] + 1, now,
                                  expires_at.isoformat() if expires_at else None, row["id"]))
                return int(row["id"])
            cursor = conn.execute("""INSERT INTO memory_facts
              (tenant_id,user_id,session_id,fact_key,content,category,tier,importance,confidence,
               embedding_json,created_at,updated_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (namespace.tenant_id, namespace.user_id, namespace.session_id, key, content, category,
               tier, importance, confidence, embedding, now, now,
               expires_at.isoformat() if expires_at else None))
            return int(cursor.lastrowid)

    def remember_turn(self, namespace: MemoryNamespace, user_text: str) -> list[int]:
        return [self.remember(namespace, **fact) for fact in self.extract_facts(user_text)]

    def list_facts(self, namespace: MemoryNamespace, include_inactive: bool = False) -> list[dict]:
        where = "tenant_id=? AND user_id=?"
        params: list[Any] = [namespace.tenant_id, namespace.user_id]
        if not include_inactive:
            where += " AND status='active' AND (expires_at IS NULL OR expires_at>?)"
            params.append(_now().isoformat())
        with self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM memory_facts WHERE {where} ORDER BY importance DESC,updated_at DESC", params).fetchall()
        return [dict(row) for row in rows]

    def get_profile(self, namespace: MemoryNamespace) -> dict[str, list[str]]:
        profile = {"roles": [], "preferences": [], "metrics": []}
        mapping = {"role": "roles", "preference": "preferences", "metric": "metrics"}
        for row in self.list_facts(namespace):
            target = mapping.get(row["category"])
            if target:
                profile[target].append(row["content"])
        return profile

    def recall(self, namespace: MemoryNamespace, query: str, top_k: int = 5) -> list[dict]:
        query_vector = self._embed(query)
        scored = []
        now = _now()
        for row in self.list_facts(namespace):
            updated = datetime.fromisoformat(row["updated_at"])
            age = max(0.0, (now - updated).total_seconds() / 86400)
            score = .72 * self._cosine(query_vector, json.loads(row["embedding_json"])) + .2 * row["importance"] + .08 * math.exp(-age / 180)
            scored.append((score, row))
        selected = sorted(scored, key=lambda item: item[0], reverse=True)[:top_k]
        ids = [row["id"] for _, row in selected]
        if ids:
            marks = ",".join("?" for _ in ids)
            with self._lock, self._connect() as conn:
                conn.execute(f"UPDATE memory_facts SET access_count=access_count+1,last_accessed_at=? WHERE id IN ({marks})",
                             [_now().isoformat(), *ids])
        return [{**row, "score": round(score, 6)} for score, row in selected]

    def forget(self, namespace: MemoryNamespace, fact_id: int) -> int:
        with self._lock, self._connect() as conn:
            cursor = conn.execute("""UPDATE memory_facts SET status='forgotten',updated_at=?
              WHERE id=? AND tenant_id=? AND user_id=?""",
              (_now().isoformat(), fact_id, namespace.tenant_id, namespace.user_id))
            return cursor.rowcount

    def cleanup_expired(self) -> int:
        now = _now().isoformat()
        with self._lock, self._connect() as conn:
            cursor = conn.execute("""UPDATE memory_facts SET status='expired',updated_at=?
              WHERE status='active' AND expires_at IS NOT NULL AND expires_at<=?""", (now, now))
            return cursor.rowcount

    def save_summary(self, namespace: MemoryNamespace, summary: str, message_count: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("""INSERT INTO session_summaries VALUES(?,?,?,?,?,?)
              ON CONFLICT(tenant_id,user_id,session_id) DO UPDATE SET
              summary=excluded.summary,message_count=excluded.message_count,updated_at=excluded.updated_at""",
              (namespace.tenant_id, namespace.user_id, namespace.session_id,
               summary, message_count, _now().isoformat()))

    def get_summary(self, namespace: MemoryNamespace) -> str:
        with self._connect() as conn:
            row = conn.execute("""SELECT summary FROM session_summaries
              WHERE tenant_id=? AND user_id=? AND session_id=?""",
              (namespace.tenant_id, namespace.user_id, namespace.session_id)).fetchone()
        return str(row["summary"]) if row else ""

    def clear_session(self, namespace: MemoryNamespace) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("""DELETE FROM session_summaries
              WHERE tenant_id=? AND user_id=? AND session_id=?""",
              (namespace.tenant_id, namespace.user_id, namespace.session_id))


def create_long_term_memory_store(db_path: str | Path | None = None):
    if db_path is not None:
        return LongTermMemoryStore(db_path)
    database_url = os.getenv("DATABASE_URL", "").strip()
    backend = os.getenv("MEMORY_STORE_BACKEND", "postgres" if database_url else "sqlite").lower()
    if backend == "postgres":
        from .postgres_store import PostgresLongTermMemoryStore
        return PostgresLongTermMemoryStore(database_url)
    return LongTermMemoryStore()
