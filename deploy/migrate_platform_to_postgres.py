"""Idempotently migrate legacy SQLite/file metadata into the B1 PostgreSQL schema."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "agent", ROOT / "data-persistence"):
    sys.path.insert(0, str(folder))

from agent.platform_bootstrap import apply_platform_schema


def rows(path: Path, table: str):
    if not path.exists(): return []
    with sqlite3.connect(path) as conn:
        conn.row_factory=sqlite3.Row
        try:return [dict(row) for row in conn.execute(f"SELECT * FROM {table}")]
        except sqlite3.OperationalError:return []


def migrate(dsn: str, data_root: Path) -> dict:
    apply_platform_schema(dsn);counts={"users":0,"departments":0,"documents":0,"acl":0,"chat":0,"facts":0,"summaries":0}
    auth=data_root/"authz.sqlite3";chat=data_root/"chat_history.db";memory=data_root/"agent_memory.db"
    with psycopg.connect(dsn) as conn,conn.cursor() as cur:
        for row in rows(auth,"departments"):
            cur.execute("INSERT INTO departments(tenant_id,department_id,name,parent_id) VALUES('default',%s,%s,%s) ON CONFLICT(tenant_id,department_id) DO UPDATE SET name=EXCLUDED.name,parent_id=EXCLUDED.parent_id",(row["department_id"],row["name"],row.get("parent_id")));counts["departments"]+=1
        for row in rows(auth,"users"):
            cur.execute("INSERT INTO users(tenant_id,user_id,name,department_id,active) VALUES('default',%s,%s,%s,%s) ON CONFLICT(tenant_id,user_id) DO UPDATE SET name=EXCLUDED.name,department_id=EXCLUDED.department_id,active=EXCLUDED.active",(row["user_id"],row["name"],row.get("department_id"),bool(row.get("active",1))));counts["users"]+=1
        for row in rows(auth,"documents"):
            cur.execute("INSERT INTO documents(tenant_id,doc_id,title,status) VALUES(%s,%s,%s,'active') ON CONFLICT(tenant_id,doc_id) DO UPDATE SET title=EXCLUDED.title",(row.get("tenant_id","default"),row["doc_id"],row.get("title","")));counts["documents"]+=1
        tenants={row["doc_id"]:row.get("tenant_id","default") for row in rows(auth,"documents")}
        for row in rows(auth,"document_acl"):
            cur.execute("INSERT INTO document_acl(tenant_id,doc_id,subject_type,subject_id) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",(tenants.get(row["doc_id"],"default"),row["doc_id"],row["subject_type"],row["subject_id"]));counts["acl"]+=1
        for row in rows(chat,"chat_history"):
            cur.execute("""INSERT INTO chat_history(trace_id,tenant_id,user_id,session_id,user_query,assistant_answer,status,latency_ms,created_at)
              VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s::timestamptz) ON CONFLICT(trace_id) DO NOTHING""",(row["trace_id"],row.get("tenant_id","default"),row.get("user_id","anonymous"),row.get("session_id"),row["user_query"],row.get("assistant_answer"),row["status"],row.get("latency_ms"),row["timestamp"]));counts["chat"]+=1
        for row in rows(memory,"memory_facts"):
            cur.execute("""INSERT INTO memory_facts(tenant_id,user_id,session_id,fact_key,content,category,tier,importance,confidence,embedding_json,status,version,access_count,created_at,updated_at,last_accessed_at,expires_at)
              VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s::timestamptz,%s::timestamptz,%s::timestamptz,%s::timestamptz)
              ON CONFLICT(tenant_id,user_id,fact_key) DO UPDATE SET content=EXCLUDED.content,version=GREATEST(memory_facts.version,EXCLUDED.version),updated_at=GREATEST(memory_facts.updated_at,EXCLUDED.updated_at)""",
              (row["tenant_id"],row["user_id"],row.get("session_id",""),row["fact_key"],row["content"],row.get("category","general"),row.get("tier","fact"),row.get("importance",.5),row.get("confidence",.8),row.get("embedding_json","[]"),row.get("status","active"),row.get("version",1),row.get("access_count",0),row["created_at"],row["updated_at"],row.get("last_accessed_at"),row.get("expires_at")));counts["facts"]+=1
        for row in rows(memory,"session_summaries"):
            cur.execute("""INSERT INTO session_summaries(tenant_id,user_id,session_id,summary,message_count,updated_at)
              VALUES(%s,%s,%s,%s,%s,%s::timestamptz) ON CONFLICT(tenant_id,user_id,session_id)
              DO UPDATE SET summary=EXCLUDED.summary,message_count=EXCLUDED.message_count,updated_at=EXCLUDED.updated_at""",
              (row["tenant_id"],row["user_id"],row["session_id"],row["summary"],row.get("message_count",0),row["updated_at"]));counts["summaries"]+=1
    return counts


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--dsn",required=True);parser.add_argument("--data-root",default=str(ROOT/"data-persistence"/"data"));args=parser.parse_args()
    print(json.dumps(migrate(args.dsn,Path(args.data_root)),ensure_ascii=False,indent=2))
